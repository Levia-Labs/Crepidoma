using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace Crepidoma.EditorTools
{
    /// <summary>The identity to write into a Windows executable and how to sign it.</summary>
    internal sealed class StampRequest
    {
        private static readonly string[] SigningOnly = { "timestamp-url", "signtool" };

        internal static readonly string[] Flags = { "certificate-machine-store" };

        internal static readonly string[] Options =
            new[]
            {
                "company", "product", "product-version", "copyright",
                "certificate", "certificate-password-env", "certificate-thumbprint",
            }
                .Concat(SigningOnly)
                .ToArray();

        internal string Company { get; private set; }

        internal string Product { get; private set; }

        /// <summary>Null means the project's <c>PlayerSettings.bundleVersion</c>. Not named
        /// <c>--version</c>: Unity takes that as its own flag and exits at once.</summary>
        internal string Version { get; private set; }

        internal string Copyright { get; private set; }

        /// <summary>A certificate file; with no thumbprint either, nothing is signed.</summary>
        internal string Certificate { get; private set; }

        internal string PasswordVariable { get; private set; }

        /// <summary>The SHA-1 thumbprint of a certificate in a Windows certificate store.</summary>
        internal string Thumbprint { get; private set; }

        internal bool MachineStore { get; private set; }

        internal string TimestampUrl { get; private set; }

        internal string SignTool { get; private set; }

        internal static StampRequest From(Arguments arguments)
        {
            var request = new StampRequest
            {
                Company = arguments.Required("company"),
                Product = arguments.Required("product"),
                Version = arguments.Optional("product-version"),
                Copyright = arguments.Optional("copyright"),
                Certificate = arguments.Optional("certificate"),
                Thumbprint = ParseThumbprint(arguments.Optional("certificate-thumbprint")),
                MachineStore = arguments.Flag("certificate-machine-store"),
            };

            if (request.Certificate != null && request.Thumbprint != null)
                throw new UsageException("use --certificate or --certificate-thumbprint, not both");

            if (request.MachineStore && request.Thumbprint == null)
                throw new UsageException(
                    "--certificate-machine-store needs --certificate-thumbprint"
                );

            if (request.Certificate == null && arguments.Has("certificate-password-env"))
                throw new UsageException("--certificate-password-env needs --certificate");

            if (request.Certificate == null && request.Thumbprint == null)
            {
                string stray = SigningOnly.FirstOrDefault(arguments.Has);

                if (stray != null)
                    throw new UsageException(
                        $"--{stray} needs --certificate-thumbprint or --certificate"
                    );

                return request;
            }

            if (request.Certificate != null)
                request.PasswordVariable = arguments.Required("certificate-password-env");

            request.TimestampUrl = arguments.Required("timestamp-url");
            request.SignTool = arguments.Optional("signtool");
            return request;
        }

        // Windows dialogs show a thumbprint with spaces and copy invisible marks with it.
        private static string ParseThumbprint(string text)
        {
            if (text == null)
                return null;

            var digits = new string(
                text.Where(c =>
                        !char.IsWhiteSpace(c)
                        && char.GetUnicodeCategory(c) != UnicodeCategory.Format
                    )
                    .ToArray()
            ).ToUpperInvariant();

            return digits.Length == 40 && digits.All(Uri.IsHexDigit)
                ? digits
                : throw new UsageException(
                    "--certificate-thumbprint is not a SHA-1 thumbprint of 40 hex digits"
                );
        }
    }

    /// <summary>
    /// Stamps and optionally signs a built Windows executable, in that order:
    /// <c>-executeMethod Crepidoma.EditorTools.StampCommand.Run --exe PATH --company NAME
    /// --product NAME [--product-version V] [--copyright TEXT] [--report FILE]</c>. To sign, add
    /// <c>--certificate-thumbprint SHA1 --timestamp-url URL [--certificate-machine-store]</c>,
    /// or <c>--certificate PFX --certificate-password-env VARIABLE --timestamp-url URL</c>, and
    /// <c>[--signtool PATH]</c>. A password is read from the named environment variable only.
    /// </summary>
    public static class StampCommand
    {
        public static void Run() => CommandRunner.Run("stamp", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                StampRequest.Options.Concat(new[] { "exe", "report" }).ToArray(),
                StampRequest.Flags
            );
            string exe = ProjectPaths.ExistingFile(arguments, "exe");
            StampRequest request = StampRequest.From(arguments);
            ExecutableStamp.RequireWindowsEditor();
            SigningPlan signing = CodeSigning.Prepare(
                request,
                ProjectPaths.Root,
                Environment.GetEnvironmentVariable
            );
            string outcome = ExecutableStamp.Apply(exe, request, signing);
            CommandResult result = CommandResult.Of(
                true,
                "stamp",
                $"{ProjectPaths.Display(ProjectPaths.Root, exe)}, {outcome}"
            );
            result.ReportPath = ProjectPaths.ReportPath(arguments);
            return result;
        }
    }
}
