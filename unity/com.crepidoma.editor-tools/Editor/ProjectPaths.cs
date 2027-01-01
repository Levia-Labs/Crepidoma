using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

namespace Crepidoma.EditorTools
{
    /// <summary>Paths relative to the Unity project of the running editor.</summary>
    internal static class ProjectPaths
    {
        // Unity fixes these two folder names directly under the project root.
        private static readonly string[] AssetRoots = { "Assets", "Packages" };

        /// <summary>The folder that holds <c>Assets</c>.</summary>
        internal static string Root => Path.GetDirectoryName(Path.GetFullPath(Application.dataPath));

        private static StringComparison Comparison =>
            Path.DirectorySeparatorChar == '\\'
                ? StringComparison.OrdinalIgnoreCase
                : StringComparison.Ordinal;

        /// <summary>The absolute path; a relative one starts at the project root.</summary>
        internal static string Resolve(string root, string path) =>
            Path.GetFullPath(Path.Combine(root, path));

        /// <summary>Forward slashes, relative when the path is inside the project.</summary>
        internal static string Display(string root, string path)
        {
            string full = Resolve(root, path).Replace('\\', '/');
            string prefix = Path.GetFullPath(root).Replace('\\', '/').TrimEnd('/') + "/";

            return full.StartsWith(prefix, Comparison) ? full.Substring(prefix.Length) : full;
        }

        /// <summary>A folder under Assets or Packages as the asset database writes it.</summary>
        internal static string AssetFolder(string root, string folder)
        {
            string relative = Display(root, folder.Replace('\\', '/')).TrimEnd('/');
            int slash = relative.IndexOf('/');
            string head = slash < 0 ? relative : relative.Substring(0, slash);
            string known = AssetRoots.FirstOrDefault(name => name.Equals(head, Comparison));

            if (known == null)
                throw new UsageException(
                    $"--folder {folder}: not under {string.Join(" or ", AssetRoots)} of the project"
                );

            return known + relative.Substring(head.Length);
        }

        /// <summary>The <c>--folder</c> values, each checked to exist.</summary>
        internal static string[] Folders(Arguments arguments)
        {
            IReadOnlyList<string> given = arguments.RequiredAll("folder");
            string root = Root;

            return given
                .Select(folder =>
                {
                    string normalized = AssetFolder(root, folder);

                    return AssetDatabase.IsValidFolder(normalized)
                        ? normalized
                        : throw new UsageException($"--folder {folder}: no such folder");
                })
                .ToArray();
        }

        /// <summary>The resolved <c>--report</c> path, or null.</summary>
        internal static string ReportPath(Arguments arguments)
        {
            string report = arguments.Optional("report");
            return report == null ? null : Resolve(Root, report);
        }

        /// <summary>The resolved path of a required argument that must name an existing file.</summary>
        internal static string ExistingFile(Arguments arguments, string name)
        {
            string path = Resolve(Root, arguments.Required(name));

            return File.Exists(path)
                ? path
                : throw new UsageException($"--{name}: no such file {Display(Root, path)}");
        }
    }
}
