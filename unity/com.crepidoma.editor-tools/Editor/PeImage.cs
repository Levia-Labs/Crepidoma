using System;
using System.IO;
using System.Text;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Reads just enough of a PE file to tell whether its resources can be rewritten without
    /// loss. The numbers are the offsets of Microsoft's PE format.
    /// </summary>
    internal static class PeImage
    {
        private const string NotPe = "it is not a Windows executable";

        /// <summary>Why the image must not be rewritten, or null.</summary>
        internal static string Refusal(Stream stream)
        {
            try
            {
                using var reader = new BinaryReader(stream, Encoding.ASCII, true);
                return Read(reader);
            }
            catch (EndOfStreamException)
            {
                return NotPe;
            }
        }

        private static string Read(BinaryReader reader)
        {
            ushort Short(long at)
            {
                reader.BaseStream.Position = at;
                return reader.ReadUInt16();
            }

            uint Long(long at)
            {
                reader.BaseStream.Position = at;
                return reader.ReadUInt32();
            }

            if (Short(0) != 0x5A4D) // MZ
                return NotPe;

            long header = Long(0x3C);

            if (Long(header) != 0x4550) // PE
                return NotPe;

            int sections = Short(header + 6);
            int optionalSize = Short(header + 20);
            long optional = header + 24;
            ushort magic = Short(optional);

            if (magic != 0x10B && magic != 0x20B) // PE32, PE32+
                return NotPe;

            long directories = optional + (magic == 0x20B ? 112 : 96);

            // Directory 4 is the certificate table: a file offset and a size.
            if (Long(directories - 4) > 4 && Long(directories + 4 * 8 + 4) != 0)
                return "it is signed; stamp first, then sign";

            long end = Long(optional + 60); // SizeOfHeaders

            for (int i = 0; i < sections; i++)
            {
                long section = optional + optionalSize + i * 40;
                long size = Long(section + 16);

                if (size > 0)
                    end = Math.Max(end, Long(section + 20) + size);
            }

            if (reader.BaseStream.Length < end)
                return NotPe;

            return reader.BaseStream.Length > end
                ? "it has data after the last section, which rewriting resources would drop"
                : null;
        }
    }
}
