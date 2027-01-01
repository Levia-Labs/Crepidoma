using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEngine;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// What a command found: exit code 0 ok, 1 finding or failure, 2 usage; a one-line summary
    /// and the detail lines.
    /// </summary>
    public sealed class CommandResult
    {
        public CommandResult(int exitCode, string summary, IEnumerable<string> lines = null)
        {
            ExitCode = exitCode;
            Summary = summary.Replace("\r", "").Replace('\n', ' ');
            Lines = lines?.ToList() ?? new List<string>();
        }

        public int ExitCode { get; }

        public string Summary { get; }

        public IReadOnlyList<string> Lines { get; }

        /// <summary>Where <c>--report</c> asked for the full detail, or null.</summary>
        public string ReportPath { get; set; }

        internal static CommandResult Of(
            bool passed,
            string command,
            string detail,
            IEnumerable<string> lines = null
        ) =>
            new CommandResult(
                passed ? 0 : 1,
                $"{command} {(passed ? "ok" : "failed")}: {detail}",
                lines
            );
    }

    /// <summary>Runs a command, logs what it found and, in batch mode, exits with its code.</summary>
    internal static class CommandRunner
    {
        private const string Tag = "[crepidoma]";

        internal static CommandResult Evaluate(string command, Func<CommandResult> body)
        {
            try
            {
                return body();
            }
            catch (UsageException e)
            {
                return new CommandResult(2, $"{command} failed: {e.Message}");
            }
            catch (Exception e)
            {
                return new CommandResult(1, $"{command} failed: {e.Message}", new[] { e.ToString() });
            }
        }

        internal static void Run(string command, Func<string[], CommandResult> execute)
        {
            CommandResult result = Evaluate(
                command,
                () => Report(execute(Environment.GetCommandLineArgs()))
            );
            LogType level = result.ExitCode == 0 ? LogType.Log : LogType.Error;

            foreach (string line in result.Lines)
                Write(level, line);

            Write(level, result.Summary);

            if (Application.isBatchMode)
                EditorApplication.Exit(result.ExitCode);
        }

        private static CommandResult Report(CommandResult result)
        {
            if (result.ReportPath == null)
                return result;

            Directory.CreateDirectory(Path.GetDirectoryName(result.ReportPath));
            var text = new StringBuilder().Append(result.Summary).Append('\n');

            foreach (string line in result.Lines)
                text.Append(line).Append('\n');

            File.WriteAllText(result.ReportPath, text.ToString(), new UTF8Encoding(false));
            return result;
        }

        private static void Write(LogType level, string line) =>
            Debug.LogFormat(level, LogOption.NoStacktrace, null, "{0} {1}", Tag, line);
    }
}
