using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

namespace Crepidoma.EditorTools
{
    /// <summary>A file that records which state the content on disk was built from.</summary>
    internal static class ContentStamp
    {
        // Addressables names its content catalog "catalog*".
        private const string CatalogPattern = "catalog*";

        internal static string Combine(IEnumerable<string> lines, string salt)
        {
            var hash = new Hash128();
            hash.Append(salt);

            foreach (string line in lines)
                hash.Append(line);

            return hash.ToString();
        }

        // Which profile is saved as active says nothing about what a build holds.
        internal static string WithoutActiveProfile(string text) =>
            string.Join(
                "\n",
                text.Split('\n')
                    .Select(line => line.TrimEnd('\r'))
                    .Where(line => !line.TrimStart().StartsWith("m_ActiveProfileId:"))
            );

        internal static bool IsCurrent(string stamp, string key, string output) =>
            File.Exists(stamp)
            && File.ReadAllText(stamp).Trim() == key
            && Directory.Exists(output)
            && Directory.EnumerateFiles(output, CatalogPattern).Any();

        internal static void Write(string stamp, string key)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(stamp));
            File.WriteAllText(stamp, key);
        }
    }
}
