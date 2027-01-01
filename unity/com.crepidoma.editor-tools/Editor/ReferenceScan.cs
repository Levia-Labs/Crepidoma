using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace Crepidoma.EditorTools
{
    internal enum AssetKind
    {
        Prefab,
        Scene,
        Data,
        Skipped,
    }

    /// <summary>Finds missing scripts, missing prefabs and dangling references. Never writes.</summary>
    internal static class ReferenceScan
    {
        /// <summary>
        /// How an asset is read. <paramref name="native"/> is an asset Unity itself serializes,
        /// <paramref name="yaml"/> a text-serialized Unity file; the rest hold no references
        /// this scan can read.
        /// </summary>
        internal static AssetKind Kind(string path, bool native, bool yaml)
        {
            switch (Path.GetExtension(path).ToLowerInvariant())
            {
                case ".prefab":
                    return AssetKind.Prefab;
                case ".unity":
                    return AssetKind.Scene;
                default:
                    return native || yaml ? AssetKind.Data : AssetKind.Skipped;
            }
        }

        internal static CommandResult Verdict(
            int prefabs,
            int scenes,
            int data,
            List<string> findings,
            IReadOnlyList<string> skipped
        )
        {
            string unread = "not scanned: " + Unread(skipped);

            if (prefabs + scenes + data == 0)
                return CommandResult.Of(
                    false,
                    "references",
                    "no prefabs, scenes or data assets under the given folders, "
                        + $"nothing was checked; {unread}"
                );

            return CommandResult.Of(
                findings.Count == 0,
                "references",
                $"{prefabs} prefabs, {scenes} scenes, {data} other assets, "
                    + $"findings {findings.Count}; {unread}",
                findings
            );
        }

        // Files by extension, the most frequent first; the .meta import settings are never read.
        private static string Unread(IReadOnlyList<string> skipped) =>
            string.Join(
                ", ",
                skipped
                    .GroupBy(path => Path.GetExtension(path).ToLowerInvariant())
                    .OrderByDescending(group => group.Count())
                    .ThenBy(group => group.Key.Length == 0)
                    .ThenBy(group => group.Key, StringComparer.Ordinal)
                    .Select(group =>
                        $"{group.Count()} {(group.Key.Length > 0 ? group.Key : "without extension")}"
                    )
                    .Concat(new[] { "import settings" })
            );

        /// <summary>Adds one line per fault in the object and everything under it.</summary>
        internal static void Inspect(GameObject root, string asset, List<string> findings) =>
            Walk(root, root.name, asset, findings, new HashSet<Object>());

        /// <summary>
        /// The objects of one asset file, main and sub-assets. Hierarchy objects are left to
        /// <see cref="Inspect"/>; an entry that failed to load has lost its script.
        /// </summary>
        internal static void InspectAsset(Object[] objects, string asset, List<string> findings)
        {
            var seen = new HashSet<Object>();

            for (int i = 0; i < objects.Length; i++)
            {
                Object target = objects[i];

                if (!target)
                    findings.Add($"{asset}: sub-asset {i}: missing script");
                else if (!(target is GameObject || target is Component))
                    Read(target, $"{asset}: {target.name}", asset, findings, seen);
            }
        }

        private static void Walk(
            GameObject target,
            string where,
            string asset,
            List<string> findings,
            HashSet<Object> seen
        )
        {
            if (PrefabUtility.IsPrefabAssetMissing(target))
                findings.Add($"{asset}: {where}: missing prefab");

            foreach (Component component in target.GetComponents<Component>())
            {
                if (component)
                    Read(component, $"{asset}: {where}", asset, findings, seen);
                else
                    findings.Add($"{asset}: {where}: missing script");
            }

            foreach (Transform child in target.transform)
                Walk(child.gameObject, $"{where}/{child.name}", asset, findings, seen);
        }

        private static void Read(
            Object target,
            string where,
            string asset,
            List<string> findings,
            HashSet<Object> seen
        )
        {
            if (!seen.Add(target))
                return;

            using var serialized = new SerializedObject(target);
            SerializedProperty script = serialized.FindProperty("m_Script");

            if (script != null && !script.objectReferenceValue)
                findings.Add($"{where}: missing script");

            SerializedProperty property = serialized.GetIterator();
            bool enter = true;

            while (property.Next(enter))
            {
                enter = property.propertyType != SerializedPropertyType.String;

                if (
                    property.propertyType != SerializedPropertyType.ObjectReference
                    || property.propertyPath == "m_Script"
                )
                    continue;

                Object value = property.objectReferenceValue;

                // An object embedded in a scene lives in no asset file; read it from here.
                if (value && !(value is GameObject || value is Component))
                {
                    if (!EditorUtility.IsPersistent(value))
                        Read(value, $"{asset}: {value.name}", asset, findings, seen);
                }
                else if (!value && IsDangling(property))
                    findings.Add(
                        $"{where} {target.GetType().Name}.{property.propertyPath}: missing reference"
                    );
            }
        }

        // A reference that still names an object which cannot be resolved.
        private static bool IsDangling(SerializedProperty property)
        {
#if UNITY_6000_4_OR_NEWER
            return !property.objectReferenceEntityIdValue.Equals(EntityId.None);
#else
            return property.objectReferenceInstanceIDValue != 0;
#endif
        }
    }
}
