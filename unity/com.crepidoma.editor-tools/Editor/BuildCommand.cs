using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEngine;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Player build from the command line:
    /// <c>-buildTarget T -executeMethod Crepidoma.EditorTools.BuildCommand.Run --target T
    /// --output PATH</c>, plus <c>--backend mono|il2cpp</c>, <c>--scene PATH</c> (repeatable,
    /// default the enabled scenes of Build Settings), <c>--define NAME</c> (repeatable),
    /// <c>--development</c>, <c>--report FILE</c> and <c>--stamp</c> with the arguments of
    /// <see cref="StampCommand"/>. Settings it changes are put back after the build.
    /// </summary>
    public static class BuildCommand
    {
        private const int MaxErrorLines = 20;

        public static void Run() => CommandRunner.Run("build", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            BuildRequest request = BuildRequest.Parse(commandLine);
            BuildTarget active = EditorUserBuildSettings.activeBuildTarget;

            if (request.Target != active)
                throw new UsageException(
                    $"--target {request.Target} is not the active build target ({active}): start "
                        + "Unity with -buildTarget; if it is already given, that platform module "
                        + "is not installed"
                );

            string root = ProjectPaths.Root;
            SigningPlan signing = null;

            if (request.Stamp != null)
            {
                ExecutableStamp.RequireWindowsEditor();
                signing = CodeSigning.Prepare(request.Stamp, root, Environment.GetEnvironmentVariable);
            }

            string[] scenes = Scenes(request, root);
            string output = ProjectPaths.Resolve(root, request.Output);
            Directory.CreateDirectory(Path.GetDirectoryName(output));

            CommandResult result = Build(request, scenes, output, root);

            if (result.ExitCode == 0 && request.Stamp != null)
                result = new CommandResult(
                    0,
                    result.Summary + ", " + ExecutableStamp.Apply(output, request.Stamp, signing),
                    result.Lines
                );

            result.ReportPath = ProjectPaths.ReportPath(request.Source);
            return result;
        }

        private static string[] Scenes(BuildRequest request, string root)
        {
            if (request.Scenes.Count == 0)
            {
                string[] enabled = EditorBuildSettings
                    .scenes.Where(scene => scene.enabled)
                    .Select(scene => scene.path)
                    .ToArray();

                return enabled.Length > 0
                    ? enabled
                    : throw new UsageException(
                        "no scenes: pass --scene or enable one in Build Settings"
                    );
            }

            return request
                .Scenes.Select(scene =>
                {
                    string path = ProjectPaths.Resolve(root, scene);

                    return File.Exists(path) && path.EndsWith(".unity", StringComparison.OrdinalIgnoreCase)
                        ? ProjectPaths.Display(root, path)
                        : throw new UsageException($"--scene {scene}: no such scene");
                })
                .ToArray();
        }

        private static CommandResult Build(
            BuildRequest request,
            string[] scenes,
            string output,
            string root
        )
        {
            BuildTargetGroup group = BuildPipeline.GetBuildTargetGroup(request.Target);
            NamedBuildTarget named = NamedBuildTarget.FromBuildTargetGroup(group);
            ScriptingImplementation previous = PlayerSettings.GetScriptingBackend(named);
            bool previousBundle = EditorUserBuildSettings.buildAppBundle;

            try
            {
                if (request.Backend.HasValue)
                    PlayerSettings.SetScriptingBackend(named, request.Backend.Value);

                if (request.Target == BuildTarget.Android)
                    EditorUserBuildSettings.buildAppBundle = output.EndsWith(
                        ".aab",
                        StringComparison.OrdinalIgnoreCase
                    );

                string backend = PlayerSettings.GetScriptingBackend(named).ToString();
                BuildReport report = BuildPipeline.BuildPlayer(
                    new BuildPlayerOptions
                    {
                        scenes = scenes,
                        locationPathName = output,
                        target = request.Target,
                        targetGroup = group,
                        options = request.Development ? BuildOptions.Development : BuildOptions.None,
                        extraScriptingDefines = request.Defines.ToArray(),
                    }
                );

                return Summarize(report, request.Target, backend, ProjectPaths.Display(root, output));
            }
            finally
            {
                if (request.Backend.HasValue)
                    PlayerSettings.SetScriptingBackend(named, previous);

                EditorUserBuildSettings.buildAppBundle = previousBundle;
            }
        }

        private static CommandResult Summarize(
            BuildReport report,
            BuildTarget target,
            string backend,
            string output
        )
        {
            UnityEditor.Build.Reporting.BuildSummary totals = report.summary;
            bool passed = totals.result == BuildResult.Succeeded;
            IEnumerable<string> errors = report
                .steps.SelectMany(step => step.messages)
                .Where(message =>
                    message.type == LogType.Error || message.type == LogType.Exception
                )
                .Select(message => message.content)
                .Take(MaxErrorLines);

            return new CommandResult(
                passed ? 0 : 1,
                BuildSummary.Line(
                    passed ? "ok" : "failed",
                    target,
                    backend,
                    totals.totalSize,
                    totals.totalTime.TotalSeconds,
                    totals.totalErrors,
                    totals.totalWarnings,
                    output
                ),
                passed ? null : errors
            );
        }
    }
}
