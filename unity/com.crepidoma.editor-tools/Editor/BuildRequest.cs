using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using UnityEditor;

namespace Crepidoma.EditorTools
{
    /// <summary>The inputs of one player build, read from the command line.</summary>
    internal sealed class BuildRequest
    {
        private static readonly string[] BuildOptionNames =
        {
            "target", "output", "backend", "scene", "define", "report",
        };

        private static readonly string[] Flags =
            new[] { "development", "stamp" }.Concat(StampRequest.Flags).ToArray();

        internal BuildTarget Target { get; private set; }

        internal ScriptingImplementation? Backend { get; private set; }

        internal string Output { get; private set; }

        internal IReadOnlyList<string> Scenes { get; private set; }

        internal IReadOnlyList<string> Defines { get; private set; }

        internal bool Development { get; private set; }

        /// <summary>Null unless <c>--stamp</c> is given.</summary>
        internal StampRequest Stamp { get; private set; }

        internal Arguments Source { get; private set; }

        internal bool IsWindows =>
            Target == BuildTarget.StandaloneWindows || Target == BuildTarget.StandaloneWindows64;

        internal static BuildRequest Parse(IReadOnlyList<string> commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                BuildOptionNames.Concat(StampRequest.Options).ToArray(),
                Flags
            );
            var request = new BuildRequest
            {
                Source = arguments,
                Target = ParseTarget(arguments.Required("target")),
                Output = arguments.Required("output"),
                Backend = ParseBackend(arguments.Optional("backend")),
                Scenes = arguments.All("scene"),
                Defines = arguments.Split("define"),
                Development = arguments.Flag("development"),
            };

            if (request.IsWindows && !request.Output.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                throw new UsageException("--output must name a .exe file for a Windows target");

            if (!arguments.Flag("stamp"))
            {
                string stray =
                    StampRequest.Options.FirstOrDefault(arguments.Has)
                    ?? StampRequest.Flags.FirstOrDefault(arguments.Flag);

                if (stray != null)
                    throw new UsageException($"--{stray} needs --stamp");

                return request;
            }

            if (!request.IsWindows)
                throw new UsageException("--stamp is for Windows targets");

            request.Stamp = StampRequest.From(arguments);
            return request;
        }

        private static BuildTarget ParseTarget(string text)
        {
            string name = Enum.GetNames(typeof(BuildTarget))
                .FirstOrDefault(n => n.Equals(text, StringComparison.OrdinalIgnoreCase));

            if (name == null || name == nameof(BuildTarget.NoTarget))
                throw new UsageException(
                    "--target is not a BuildTarget name, such as StandaloneWindows64, "
                        + "StandaloneLinux64, StandaloneOSX, Android, iOS or WebGL"
                );

            return (BuildTarget)Enum.Parse(typeof(BuildTarget), name);
        }

        private static ScriptingImplementation? ParseBackend(string text)
        {
            switch (text?.ToLowerInvariant())
            {
                case null:
                    return null;
                case "mono":
                case "mono2x":
                    return ScriptingImplementation.Mono2x;
                case "il2cpp":
                    return ScriptingImplementation.IL2CPP;
                default:
                    throw new UsageException("--backend must be mono or il2cpp");
            }
        }
    }

    /// <summary>The one line a build ends with.</summary>
    internal static class BuildSummary
    {
        private const double Megabyte = 1024 * 1024;

        internal static string Line(
            string outcome,
            BuildTarget target,
            string backend,
            ulong bytes,
            double seconds,
            int errors,
            int warnings,
            string output
        ) =>
            string.Format(
                CultureInfo.InvariantCulture,
                "build {0}: target {1}, backend {2}, size {3:0.0} MB, time {4:0.0} s, "
                    + "errors {5}, warnings {6}, output {7}",
                outcome,
                target,
                backend,
                bytes / Megabyte,
                seconds,
                errors,
                warnings,
                output
            );
    }
}
