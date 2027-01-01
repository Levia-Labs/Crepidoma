using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// One signtool run: a certificate from a store by thumbprint, or a certificate file with
    /// its password, and the timestamp server.
    /// </summary>
    internal sealed class SigningPlan
    {
        private readonly string _certificate;
        private readonly string _password;
        private readonly string _timestampUrl;
        private readonly string _thumbprint;
        private readonly bool _machineStore;

        internal SigningPlan(
            string tool,
            string certificate,
            string password,
            string timestampUrl,
            string thumbprint = null,
            bool machineStore = false
        )
        {
            Tool = tool;
            _certificate = certificate;
            _password = password;
            _timestampUrl = timestampUrl;
            _thumbprint = thumbprint;
            _machineStore = machineStore;
        }

        internal string Tool { get; }

        internal string Certificate => _certificate;

        internal string[] Arguments(string exe)
        {
            var arguments = new List<string> { "sign", "/fd", "SHA256" };

            if (_thumbprint == null)
                arguments.AddRange(new[] { "/f", _certificate, "/p", _password });
            else
            {
                if (_machineStore)
                    arguments.Add("/sm");

                arguments.AddRange(new[] { "/sha1", _thumbprint });
            }

            arguments.AddRange(new[] { "/tr", _timestampUrl, "/td", "SHA256", exe });
            return arguments.ToArray();
        }

        /// <summary>The text without the password, however it was quoted or escaped.</summary>
        internal string Redact(string text)
        {
            if (string.IsNullOrEmpty(_password))
                return text;

            string quoted = CodeSigning.Join(new[] { _password });
            string inner = quoted.StartsWith("\"") && quoted.Length > 1
                ? quoted.Substring(1, quoted.Length - 2)
                : quoted;
            string escaped = _password.Replace("\\", "\\\\").Replace("\"", "\\\"");
            string[] forms = { "\"" + escaped + "\"", escaped, quoted, inner, _password };

            // Longest first, so that a shorter form does not leave a longer one in pieces.
            foreach (string form in forms.Where(f => f.Length > 0).OrderByDescending(f => f.Length))
                text = text.Replace(form, "***");

            return text;
        }
    }

    /// <summary>
    /// Authenticode signing with the Windows SDK's <c>signtool</c>. A store certificate needs
    /// no password. signtool takes a file's password as an argument, so other processes of the
    /// machine can see it while it runs.
    /// </summary>
    internal static class CodeSigning
    {
        private const string ToolName = "signtool.exe";
        private const string ToolVariable = "CREPIDOMA_SIGNTOOL";

        /// <summary>Checks every signing input before anything is changed; null means unsigned.</summary>
        internal static SigningPlan Prepare(
            StampRequest request,
            string root,
            Func<string, string> environment
        )
        {
            if (request.Thumbprint != null)
                return new SigningPlan(
                    FindSignTool(request.SignTool, root, environment),
                    null,
                    null,
                    request.TimestampUrl,
                    request.Thumbprint,
                    request.MachineStore
                );

            if (request.Certificate == null)
                return null;

            string certificate = ProjectPaths.Resolve(root, request.Certificate);

            if (!File.Exists(certificate))
                throw new UsageException($"--certificate: no such file {certificate}");

            string password = environment(request.PasswordVariable);

            if (string.IsNullOrEmpty(password))
                throw new UsageException(
                    $"environment variable {request.PasswordVariable}, named by "
                        + "--certificate-password-env, is not set"
                );

            return new SigningPlan(
                FindSignTool(request.SignTool, root, environment),
                certificate,
                password,
                request.TimestampUrl
            );
        }

        /// <summary>Argument, then variable, then PATH, then the newest Windows SDK.</summary>
        internal static string FindSignTool(
            string argument,
            string root,
            Func<string, string> environment
        )
        {
            string named = argument ?? environment(ToolVariable);

            if (!string.IsNullOrEmpty(named))
            {
                string path = ProjectPaths.Resolve(root, named);
                string source = argument != null ? "--signtool" : ToolVariable;

                return File.Exists(path)
                    ? path
                    : throw new UsageException($"{source}: no such file {path}");
            }

            string[] onPath = (environment("PATH") ?? string.Empty).Split(Path.PathSeparator);

            return onPath
                    .Where(folder => !string.IsNullOrWhiteSpace(folder))
                    .Select(folder => Path.Combine(folder.Trim().Trim('"'), ToolName))
                    .Concat(SdkTools(environment("ProgramFiles(x86)")))
                    .FirstOrDefault(File.Exists)
                ?? throw new UsageException(
                    $"{ToolName} not found: pass --signtool, set {ToolVariable} or add it to PATH"
                );
        }

        // The Windows SDK installs to "Windows Kits/10/bin/<version>/x64" under Program Files. (scrub:allow Windows SDK)
        private static IEnumerable<string> SdkTools(string programFiles)
        {
            if (string.IsNullOrEmpty(programFiles))
                return Enumerable.Empty<string>();

            string bin = Path.Combine(programFiles, "Windows Kits", "10", "bin");

            if (!Directory.Exists(bin))
                return Enumerable.Empty<string>();

            return Directory
                .GetDirectories(bin)
                .OrderByDescending(folder =>
                    Version.TryParse(Path.GetFileName(folder), out Version version)
                        ? version
                        : new Version(0, 0)
                )
                .Select(folder => Path.Combine(folder, "x64", ToolName));
        }

        /// <summary>One command line that the Microsoft C runtime splits back into the values.</summary>
        internal static string Join(IEnumerable<string> values) =>
            string.Join(" ", values.Select(Quote));

        private static string Quote(string value)
        {
            if (value.Length > 0 && value.IndexOfAny(new[] { ' ', '\t', '"' }) < 0)
                return value;

            var quoted = new StringBuilder("\"");
            int slashes = 0;

            foreach (char c in value)
            {
                if (c == '\\')
                {
                    slashes++;
                    continue;
                }

                // Backslashes are literal unless a quote follows them.
                quoted.Append('\\', c == '"' ? slashes * 2 + 1 : slashes).Append(c);
                slashes = 0;
            }

            return quoted.Append('\\', slashes * 2).Append('"').ToString();
        }

        internal static void Sign(SigningPlan plan, string exe)
        {
            var start = new ProcessStartInfo(plan.Tool, Join(plan.Arguments(exe)))
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
            };
            string output;
            int code;

            try
            {
                using Process process = Process.Start(start);
                var errors = process.StandardError.ReadToEndAsync();
                output = process.StandardOutput.ReadToEnd() + errors.Result;
                process.WaitForExit();
                code = process.ExitCode;
            }
            catch (Exception e)
            {
                // A failed start can quote the whole command line, so its message is dropped.
                string number = e is Win32Exception win ? $" {win.NativeErrorCode}" : "";
                throw new InvalidOperationException(
                    $"cannot run signtool: {e.GetType().Name}{number}"
                );
            }

            if (code != 0)
                throw new InvalidOperationException(
                    $"signtool failed ({code}): {plan.Redact(output)}"
                );
        }
    }
}
