using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// The bytes of a Windows <c>VS_VERSIONINFO</c> resource. Each node is <c>WORD wLength, WORD
    /// wValueLength, WORD wType</c>, a NUL-terminated UTF-16 key, padding to a DWORD, the value,
    /// padding, then children. The numbers in this file are the ones Microsoft documents for it.
    /// </summary>
    internal static class VersionInfoBlock
    {
        /// <summary>US English, the language Unity writes its own version resource in.</summary>
        internal const ushort Language = 0x0409;

        private const ushort CodePage = 0x04B0;
        private const string TableKey = "040904B0";
        private const uint FixedSignature = 0xFEEF04BD;
        private const ushort Binary = 0;
        private const ushort Text = 1;
        private const ushort FixedInfoSize = 52;

        /// <summary>Four 16-bit parts from the leading digits of <c>a.b.c.d</c>; others are 0.</summary>
        internal static ushort[] ParseVersion(string version)
        {
            var parts = new ushort[4];
            string[] pieces = (version ?? string.Empty).Split('.');

            for (int i = 0; i < parts.Length && i < pieces.Length; i++)
            {
                string digits = new string(pieces[i].TakeWhile(char.IsDigit).ToArray());
                ushort.TryParse(digits, out parts[i]);
            }

            return parts;
        }

        internal static string FormatVersion(ushort[] parts) => string.Join(".", parts);

        /// <summary>The string table in the order a resource compiler writes it.</summary>
        internal static IReadOnlyList<(string Key, string Value)> Strings(
            string company,
            string product,
            string exeName,
            string version,
            string copyright
        ) =>
            new[]
            {
                ("CompanyName", company),
                ("FileDescription", product),
                ("FileVersion", FormatVersion(ParseVersion(version))),
                ("InternalName", Path.GetFileNameWithoutExtension(exeName)),
                ("LegalCopyright", copyright),
                ("OriginalFilename", exeName),
                ("ProductName", product),
                ("ProductVersion", version ?? string.Empty),
            };

        internal static byte[] Encode(
            ushort[] version,
            IReadOnlyList<(string Key, string Value)> strings
        )
        {
            using var stream = new MemoryStream();
            using var writer = new BinaryWriter(stream);

            int root = Begin(writer, FixedInfoSize, Binary, "VS_VERSION_INFO");
            WriteFixedInfo(writer, version);
            Pad(writer);

            int info = Begin(writer, 0, Text, "StringFileInfo");
            int table = Begin(writer, 0, Text, TableKey);

            foreach ((string key, string value) in strings)
            {
                int entry = Begin(writer, (ushort)(value.Length + 1), Text, key);
                WriteText(writer, value);
                End(writer, entry);
                Pad(writer);
            }

            End(writer, table);
            End(writer, info);
            Pad(writer);

            int variables = Begin(writer, 0, Text, "VarFileInfo");
            int translation = Begin(writer, 4, Binary, "Translation");
            writer.Write(Language);
            writer.Write(CodePage);
            End(writer, translation);
            End(writer, variables);

            End(writer, root);
            return stream.ToArray();
        }

        private static void WriteFixedInfo(BinaryWriter writer, ushort[] version)
        {
            uint high = ((uint)version[0] << 16) | version[1];
            uint low = ((uint)version[2] << 16) | version[3];

            writer.Write(FixedSignature);
            writer.Write(0x00010000u); // dwStrucVersion (scrub:allow Win32 value)
            writer.Write(high); // dwFileVersionMS
            writer.Write(low); // dwFileVersionLS
            writer.Write(high); // dwProductVersionMS
            writer.Write(low); // dwProductVersionLS
            writer.Write(0x3Fu); // dwFileFlagsMask
            writer.Write(0u); // dwFileFlags
            writer.Write(0x00040004u); // dwFileOS: VOS_NT_WINDOWS32 (scrub:allow Win32 value)
            writer.Write(1u); // dwFileType: VFT_APP
            writer.Write(0u); // dwFileSubtype
            writer.Write(0u); // dwFileDateMS
            writer.Write(0u); // dwFileDateLS
        }

        private static int Begin(BinaryWriter writer, ushort valueLength, ushort type, string key)
        {
            int start = (int)writer.BaseStream.Position;
            writer.Write((ushort)0);
            writer.Write(valueLength);
            writer.Write(type);
            WriteText(writer, key);
            Pad(writer);
            return start;
        }

        private static void End(BinaryWriter writer, int start)
        {
            long end = writer.BaseStream.Position;
            writer.BaseStream.Position = start;
            writer.Write((ushort)(end - start));
            writer.BaseStream.Position = end;
        }

        private static void WriteText(BinaryWriter writer, string text)
        {
            writer.Write(Encoding.Unicode.GetBytes(text));
            writer.Write((ushort)0);
        }

        private static void Pad(BinaryWriter writer)
        {
            while (writer.BaseStream.Position % 4 != 0)
                writer.Write((byte)0);
        }
    }
}
