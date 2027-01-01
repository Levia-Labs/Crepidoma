using System.Collections.Generic;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class ReportTests
    {
        private static ShaderIssue Issue(string file, int line, bool error = true) =>
            new ShaderIssue(file, line, " bad token ", "D3D11", error);

        [Test]
        public void ShaderIssueReadsAsPathAndLine()
        {
            Assert.AreEqual(
                "Assets/A.shader(12): bad token [D3D11]",
                ShaderReport.Format(Issue("Assets/A.shader", 12))
            );
            Assert.AreEqual(
                "Assets/A.shader: m",
                ShaderReport.Format(new ShaderIssue("Assets/A.shader", 0, "m", "", true))
            );
        }

        [TestCase("work dir\\game\\Assets\\A.hlsl", "work dir/game", "Assets/A.hlsl")]
        [TestCase("./Assets/A.hlsl", "srv/game", "Assets/A.hlsl")]
        [TestCase("other/A.hlsl", "srv/game", "other/A.hlsl")]
        [TestCase(null, "srv/game", "")]
        public void ShaderPathsAreProjectRelative(string file, string root, string expected)
        {
            Assert.AreEqual(expected, ShaderReport.Normalize(file, root));
        }

        [Test]
        public void RepeatedShaderIssuesCollapse()
        {
            var issues = new[] { Issue("a", 1), Issue("a", 1), Issue("a", 1, false), Issue("a", 2) };

            Assert.AreEqual(3, ShaderReport.Distinct(issues).Count);
        }

        [Test]
        public void ShaderVerdictCountsErrors()
        {
            CommandResult failed = ShaderReport.Verdict(2, 1, new[] { Issue("a", 1) });
            CommandResult passed = ShaderReport.Verdict(2, 0, new[] { Issue("a", 1, false) });

            Assert.AreEqual(1, failed.ExitCode);
            Assert.AreEqual("shaders failed: 2 shaders, 1 compute, errors 1, warnings 0", failed.Summary);
            Assert.AreEqual(0, passed.ExitCode);
        }

        [Test]
        public void ShaderCheckThatReadNothingFails()
        {
            Assert.AreEqual(1, ShaderReport.Verdict(0, 0, new ShaderIssue[0]).ExitCode);
        }

        [Test]
        public void ScanThatLookedAtNothingFails()
        {
            var none = new string[0];
            var one = new List<string> { "x" };

            Assert.AreEqual(1, ReferenceScan.Verdict(0, 0, 0, new List<string>(), none).ExitCode);
            Assert.AreEqual(0, ReferenceScan.Verdict(0, 0, 1, new List<string>(), none).ExitCode);
            Assert.AreEqual(1, ReferenceScan.Verdict(1, 1, 0, one, none).ExitCode);
        }

        [Test]
        public void UsageErrorsExitTwoAndOtherErrorsExitOne()
        {
            CommandResult usage = CommandRunner.Evaluate(
                "scan", () => throw new UsageException("missing required argument --folder")
            );
            CommandResult other = CommandRunner.Evaluate(
                "scan", () => throw new System.InvalidOperationException("boom")
            );

            Assert.AreEqual(2, usage.ExitCode);
            Assert.AreEqual("scan failed: missing required argument --folder", usage.Summary);
            Assert.AreEqual(1, other.ExitCode);
            StringAssert.Contains("boom", other.Summary);
        }

        [Test]
        public void CommandsNameTheArgumentTheyMiss()
        {
            var commands = new Dictionary<string, System.Func<string[], CommandResult>>
            {
                { "--folder", ShaderCheckCommand.Execute },
                { "--input", ProfileDumpCommand.Execute },
                { "--target", BuildCommand.Execute },
                { "--exe", StampCommand.Execute },
            };

            foreach (var command in commands)
            {
                var error = Assert.Throws<UsageException>(() => command.Value(new string[0]));
                StringAssert.Contains(command.Key, error.Message);
            }

            StringAssert.Contains(
                "--folder",
                Assert.Throws<UsageException>(
                    () => ReferenceScanCommand.Execute(new string[0])
                ).Message
            );
        }

        [Test]
        public void AFolderThatDoesNotExistFails()
        {
            var error = Assert.Throws<UsageException>(
                () => ReferenceScanCommand.Execute(new[] { "--folder", "Assets/NoSuchFolder" })
            );

            StringAssert.Contains("Assets/NoSuchFolder", error.Message);
        }
    }
}
