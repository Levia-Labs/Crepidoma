using System;
using System.IO;
using System.Linq;
#if CREPIDOMA_ADDRESSABLES
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.AddressableAssets;
using UnityEditor.AddressableAssets.Build;
using UnityEditor.AddressableAssets.Settings;
using UnityEngine;
using UnityEngine.AddressableAssets;
#endif

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Addressables content build:
    /// <c>-executeMethod Crepidoma.EditorTools.AddressablesBuildCommand.Run [--profile NAME]
    /// [--clean] [--stamp FILE] [--report FILE]</c>. <c>--clean</c> builds from scratch.
    /// With <c>--stamp</c> the build is skipped when nothing the content holds has changed since
    /// the build that wrote the file and its catalog is still on disk.
    /// </summary>
    public static class AddressablesBuildCommand
    {
        public static void Run() => CommandRunner.Run("addressables", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                new[] { "profile", "stamp", "report" },
                new[] { "clean" }
            );
            CommandResult result = Build(arguments);
            result.ReportPath = ProjectPaths.ReportPath(arguments);
            return result;
        }

#if CREPIDOMA_ADDRESSABLES
        private static CommandResult Build(Arguments arguments)
        {
            AddressableAssetSettings settings = AddressableAssetSettingsDefaultObject.Settings;

            if (!settings)
                return CommandResult.Of(
                    false,
                    "addressables",
                    "this project has no Addressables settings"
                );

            int entries = settings.groups.Where(group => group).Sum(group => group.entries.Count);

            if (entries == 0)
                return CommandResult.Of(false, "addressables", "no entries, nothing to build");

            string profile = arguments.Optional("profile");

            return profile == null
                ? Build(settings, arguments, entries)
                : BuildWithProfile(settings, profile, arguments, entries);
        }

        // The build saves the settings asset with whatever profile is active, so the file is
        // put back byte for byte, whether the build worked, failed or threw.
        private static CommandResult BuildWithProfile(
            AddressableAssetSettings settings,
            string profile,
            Arguments arguments,
            int entries
        )
        {
            string id = settings.profileSettings.GetProfileId(profile);

            if (string.IsNullOrEmpty(id))
                throw new UsageException($"--profile {profile}: no such profile");

            string asset = AssetDatabase.GetAssetPath(settings);
            string previous = settings.activeProfileId;

            try
            {
                using (new RestoredFile(ProjectPaths.Resolve(ProjectPaths.Root, asset)))
                {
                    try
                    {
                        settings.activeProfileId = id;
                        return Build(settings, arguments, entries);
                    }
                    finally
                    {
                        settings.activeProfileId = previous;
                        // Nothing must save the object over the restored file on exit.
                        EditorUtility.ClearDirty(settings);
                    }
                }
            }
            finally
            {
                AssetDatabase.ImportAsset(asset, ImportAssetOptions.ForceUpdate);
            }
        }

        private static CommandResult Build(
            AddressableAssetSettings settings,
            Arguments arguments,
            int entries
        )
        {
            bool clean = arguments.Flag("clean");
            string stamp = arguments.Optional("stamp");

            if (stamp != null)
            {
                stamp = ProjectPaths.Resolve(ProjectPaths.Root, stamp);

                if (!IsText(AssetDatabase.GetAssetPath(settings)))
                    throw new UsageException(
                        "--stamp needs the Addressables settings saved as text (Force Text)"
                    );
            }

            if (
                stamp != null
                && !clean
                && ContentStamp.IsCurrent(stamp, Fingerprint(settings), Addressables.BuildPath)
            )
                return CommandResult.Of(
                    true,
                    "addressables",
                    $"content current, build skipped, {entries} entries"
                );

            if (clean)
                AddressableAssetSettings.CleanPlayerContent(settings.ActivePlayerDataBuilder);

            AddressableAssetSettings.BuildPlayerContent(out AddressablesPlayerBuildResult built);

            if (!string.IsNullOrEmpty(built.Error))
                return CommandResult.Of(false, "addressables", built.Error);

            if (stamp != null)
            {
                // The build edits settings assets; hash what the next run will read from disk.
                AssetDatabase.SaveAssets();
                ContentStamp.Write(stamp, Fingerprint(settings));
            }

            return CommandResult.Of(
                true,
                "addressables",
                FormattableString.Invariant($"{entries} entries, built in {built.Duration:0.0} s")
            );
        }

        private static bool IsText(string asset) =>
            File.ReadLines(ProjectPaths.Resolve(ProjectPaths.Root, asset))
                .FirstOrDefault()
                ?.StartsWith("%YAML", StringComparison.Ordinal) == true;

        /// <summary>
        /// Every entry, what it depends on, the group settings and the build setup. The settings
        /// asset counts by its text without the saved profile: the profile in use is in the salt.
        /// </summary>
        private static string Fingerprint(AddressableAssetSettings settings)
        {
            var entries = new List<AddressableAssetEntry>();

            foreach (AddressableAssetGroup group in settings.groups.Where(g => g))
            foreach (AddressableAssetEntry entry in group.entries)
                entry.GatherAllAssets(entries, true, true, false);

            IEnumerable<string> roots = entries
                .Select(entry => entry.AssetPath)
                .Where(path => !string.IsNullOrEmpty(path))
                .Concat(
                    AssetDatabase
                        .FindAssets("t:ScriptableObject", new[] { settings.ConfigFolder })
                        .Select(AssetDatabase.GUIDToAssetPath)
                )
                .Distinct();
            string settingsPath = AssetDatabase.GetAssetPath(settings);
            IEnumerable<string> lines = AssetDatabase
                .GetDependencies(roots.ToArray(), true)
                .OrderBy(path => path, StringComparer.Ordinal)
                .Select(path =>
                    path == settingsPath
                        ? $"{path}|"
                            + ContentStamp.WithoutActiveProfile(
                                File.ReadAllText(ProjectPaths.Resolve(ProjectPaths.Root, path))
                            )
                        : $"{path}|{AssetDatabase.GetAssetDependencyHash(path)}"
                )
                .Concat(entries.Select(entry => $"{entry.address}|{entry.AssetPath}"));

            return ContentStamp.Combine(
                lines,
                $"{Application.unityVersion}|{EditorUserBuildSettings.activeBuildTarget}|"
                    + settings.activeProfileId
            );
        }
#else
        private static CommandResult Build(Arguments arguments) =>
            throw new UsageException("com.unity.addressables is not installed in this project");
#endif
    }
}
