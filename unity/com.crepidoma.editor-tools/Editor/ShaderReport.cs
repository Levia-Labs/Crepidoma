using System;
using System.Collections.Generic;
using System.Linq;

namespace Crepidoma.EditorTools
{
    /// <summary>One shader compiler message, reduced to what the report prints.</summary>
    internal readonly struct ShaderIssue
    {
        internal ShaderIssue(string file, int line, string message, string platform, bool isError)
        {
            File = file ?? string.Empty;
            Line = line;
            Message = message ?? string.Empty;
            Platform = platform ?? string.Empty;
            IsError = isError;
        }

        internal string File { get; }

        internal int Line { get; }

        internal string Message { get; }

        internal string Platform { get; }

        internal bool IsError { get; }
    }

    /// <summary>Formats and counts shader issues; no compile needed.</summary>
    internal static class ShaderReport
    {
        /// <summary>Forward slashes, relative to the project root when inside it.</summary>
        internal static string Normalize(string file, string root)
        {
            if (string.IsNullOrWhiteSpace(file))
                return string.Empty;

            string path = file.Replace('\\', '/');
            string prefix = root.Replace('\\', '/').TrimEnd('/') + "/";

            if (path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                path = path.Substring(prefix.Length);

            return path.StartsWith("./", StringComparison.Ordinal) ? path.Substring(2) : path;
        }

        /// <summary><c>path(line): message [platform]</c>.</summary>
        internal static string Format(ShaderIssue issue)
        {
            string line = issue.Line > 0 ? $"({issue.Line})" : string.Empty;
            string platform = issue.Platform.Length > 0 ? $" [{issue.Platform}]" : string.Empty;

            return $"{issue.File}{line}: {issue.Message.Trim()}{platform}";
        }

        /// <summary>One of each printed line: a message repeats per keyword and variant.</summary>
        internal static List<ShaderIssue> Distinct(IEnumerable<ShaderIssue> issues) =>
            issues
                .GroupBy(issue => (issue.IsError, Format(issue)))
                .Select(group => group.First())
                .ToList();

        internal static CommandResult Verdict(
            int shaders,
            int computes,
            IReadOnlyCollection<ShaderIssue> issues
        )
        {
            if (shaders + computes == 0)
                return CommandResult.Of(
                    false,
                    "shaders",
                    "no shaders under the given folders, nothing was checked"
                );

            int errors = issues.Count(issue => issue.IsError);

            return CommandResult.Of(
                errors == 0,
                "shaders",
                $"{shaders} shaders, {computes} compute, errors {errors}, "
                    + $"warnings {issues.Count - errors}",
                issues
                    .OrderByDescending(issue => issue.IsError)
                    .Select(issue => (issue.IsError ? "error " : "warning ") + Format(issue))
            );
        }
    }
}
