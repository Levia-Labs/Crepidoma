using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using UnityEditor;
using UnityEngine;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Rewrites a Windows executable's version resource, which file properties, Task Manager and
    /// the firewall prompt read, then signs it. The order is stamp, then sign: rewriting
    /// resources breaks a signature, so a signed executable is refused before any write.
    /// </summary>
    internal static class ExecutableStamp
    {
        // Win32 resource type RT_VERSION and the resource id of the version block.
        private const int VersionResourceType = 16;
        private const int VersionResourceName = 1;

        internal static void RequireWindowsEditor()
        {
            if (Application.platform != RuntimePlatform.WindowsEditor)
                throw new UsageException("stamping an executable needs a Windows editor");
        }

        /// <summary>
        /// Stamps, then signs, a temporary copy beside the executable and puts it in its place
        /// only when both worked. Returns what was done, for the summary line.
        /// </summary>
        internal static string Apply(string exe, StampRequest request, SigningPlan signing)
        {
            Refuse(exe);
            byte[] block = Block(exe, request);
            string copy = Path.Combine(
                Path.GetDirectoryName(Path.GetFullPath(exe)),
                $"{Path.GetFileNameWithoutExtension(exe)}.{Guid.NewGuid():N}.tmp.exe"
            );

            try
            {
                File.Copy(exe, copy);
                WriteVersion(copy, block);

                if (signing != null)
                    CodeSigning.Sign(signing, copy);

                File.Replace(copy, exe, null);
            }
            finally
            {
                File.Delete(copy);
            }

            return signing == null ? "stamped, unsigned" : "stamped and signed";
        }

        private static void Refuse(string exe)
        {
            using FileStream stream = File.OpenRead(exe);
            string refusal = PeImage.Refusal(stream);

            if (refusal != null)
                throw new UsageException($"{Path.GetFileName(exe)} cannot be stamped: {refusal}");
        }

        private static byte[] Block(string exe, StampRequest request)
        {
            string version = request.Version ?? PlayerSettings.bundleVersion;
            string copyright = request.Copyright ?? $"© {DateTime.UtcNow.Year} {request.Company}";

            return VersionInfoBlock.Encode(
                VersionInfoBlock.ParseVersion(version),
                VersionInfoBlock.Strings(
                    request.Company,
                    request.Product,
                    Path.GetFileName(exe),
                    version,
                    copyright
                )
            );
        }

        private static void WriteVersion(string exe, byte[] block)
        {
            IntPtr handle = BeginUpdateResource(exe, false);

            if (handle == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error(), $"cannot open {exe}");

            bool written = UpdateResource(
                handle,
                new IntPtr(VersionResourceType),
                new IntPtr(VersionResourceName),
                VersionInfoBlock.Language,
                block,
                (uint)block.Length
            );
            int error = Marshal.GetLastWin32Error();

            if (!EndUpdateResource(handle, !written) && written)
                throw new Win32Exception(Marshal.GetLastWin32Error(), $"cannot save {exe}");

            if (!written)
                throw new Win32Exception(error, $"cannot write the version resource of {exe}");
        }

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        private static extern IntPtr BeginUpdateResource(string fileName, bool deleteExisting);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool UpdateResource(
            IntPtr handle,
            IntPtr type,
            IntPtr name,
            ushort language,
            byte[] data,
            uint size
        );

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool EndUpdateResource(IntPtr handle, bool discard);
    }
}
