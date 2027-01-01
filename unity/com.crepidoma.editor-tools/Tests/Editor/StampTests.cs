using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class StampTests
    {
        private string _folder;

        [SetUp]
        public void SetUp()
        {
            _folder = Path.Combine(Path.GetTempPath(), "crepidoma stamp é " + Guid.NewGuid());
            Directory.CreateDirectory(_folder);
        }

        [TearDown]
        public void TearDown() => Directory.Delete(_folder, true);

        private string Touch(params string[] parts)
        {
            string path = Path.Combine(new[] { _folder }.Concat(parts).ToArray());
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.WriteAllText(path, "");
            return path;
        }

        private static StampRequest Request(params string[] extra) =>
            StampRequest.From(
                Arguments.Parse(
                    new[] { "--company", "Example Co", "--product", "Game" }.Concat(extra).ToArray(),
                    StampRequest.Options,
                    new string[0]
                )
            );

        [TestCase("1.2.3.4", "1.2.3.4")]
        [TestCase("1.2", "1.2.0.0")]
        [TestCase("2.0.1-rc1", "2.0.1.0")]
        [TestCase("nightly", "0.0.0.0")]
        [TestCase(null, "0.0.0.0")]
        public void VersionHasFourNumbers(string version, string expected)
        {
            Assert.AreEqual(
                expected,
                VersionInfoBlock.FormatVersion(VersionInfoBlock.ParseVersion(version))
            );
        }

        [Test]
        public void NoOptionIsNamedLikeUnitysVersionFlag()
        {
            // Unity answers "--version" by printing its own version and exiting with code 0.
            CollectionAssert.DoesNotContain(StampRequest.Options, "version");
        }

        [Test]
        public void BlockStatesItsLengthAndCarriesTheStrings()
        {
            byte[] block = VersionInfoBlock.Encode(
                VersionInfoBlock.ParseVersion("1.0"),
                VersionInfoBlock.Strings("Example Co", "Game", "x.exe", "1.0", "(c) Example Co")
            );
            string text = Encoding.Unicode.GetString(block);

            Assert.AreEqual(block.Length, BitConverter.ToUInt16(block, 0));
            StringAssert.Contains("Example Co", text);
            StringAssert.Contains("OriginalFilename", text);
        }

        [Test]
        public void CertificateNeedsAPasswordVariableAndATimestampServer()
        {
            StringAssert.Contains(
                "--certificate-password-env",
                Assert.Throws<UsageException>(() => Request("--certificate", "c.pfx")).Message
            );
            StringAssert.Contains(
                "--timestamp-url",
                Assert.Throws<UsageException>(
                    () => Request("--certificate", "c.pfx", "--certificate-password-env", "V")
                ).Message
            );
            StringAssert.Contains(
                "--certificate",
                Assert.Throws<UsageException>(() => Request("--timestamp-url", "u")).Message
            );
        }

        private static StampRequest Signed(string certificate, string signtool) =>
            Request(
                "--certificate", certificate, "--certificate-password-env", "EXAMPLE_PASSWORD",
                "--timestamp-url", "http://timestamp.example.com", "--signtool", signtool
            );

        [Test]
        public void NoCertificateMeansNoSigning()
        {
            Assert.IsNull(CodeSigning.Prepare(Request(), _folder, _ => null));
        }

        [Test]
        public void SigningRefusalsNameTheInputAndNeverTheSecret()
        {
            string tool = Touch("signtool.exe");
            string certificate = Touch("c.pfx");

            var noFile = Assert.Throws<UsageException>(
                () => CodeSigning.Prepare(Signed("missing.pfx", tool), _folder, _ => "s3cret")
            );
            var noPassword = Assert.Throws<UsageException>(
                () => CodeSigning.Prepare(Signed(certificate, tool), _folder, _ => null)
            );
            var noTool = Assert.Throws<UsageException>(
                () => CodeSigning.Prepare(Signed(certificate, "gone.exe"), _folder, _ => "s3cret")
            );

            StringAssert.Contains("--certificate", noFile.Message);
            StringAssert.Contains("EXAMPLE_PASSWORD", noPassword.Message);
            StringAssert.Contains("--signtool", noTool.Message);
            StringAssert.DoesNotContain("s3cret", noFile.Message + noTool.Message);
        }

        [Test]
        public void SigntoolIsFoundByVariableThenPathThenSdk()
        {
            string variable = Touch("tools", "signtool.exe");
            string onPath = Touch("bin dir", "signtool.exe");
            Touch("programs", "Windows Kits", "10", "bin", "10.0.9.0", "x64", "signtool.exe"); // scrub:allow SDK version
            string newest = Touch(
                "programs", "Windows Kits", "10", "bin", "10.0.100.0", "x64", "signtool.exe" // scrub:allow SDK version
            );
            var env = new Dictionary<string, string>
            {
                { "CREPIDOMA_SIGNTOOL", variable },
                { "PATH", Path.GetDirectoryName(onPath) },
                { "ProgramFiles(x86)", Path.Combine(_folder, "programs") },
            };
            string Find() =>
                CodeSigning.FindSignTool(
                    null, _folder, name => env.TryGetValue(name, out string value) ? value : null
                );

            Assert.AreEqual(variable, Find());
            env.Remove("CREPIDOMA_SIGNTOOL");
            Assert.AreEqual(onPath, Find());
            env.Remove("PATH");
            Assert.AreEqual(newest, Find());
            env.Remove("ProgramFiles(x86)");
            StringAssert.Contains(
                "CREPIDOMA_SIGNTOOL", Assert.Throws<UsageException>(() => Find()).Message
            );
        }

        [Test]
        public void SigningUsesSha256AndATimestamp()
        {
            SigningPlan plan = CodeSigning.Prepare(
                Signed(Touch("c.pfx"), Touch("signtool.exe")), _folder, _ => "s3cret"
            );

            CollectionAssert.AreEqual(
                new[]
                {
                    "sign", "/fd", "SHA256", "/f", plan.Certificate, "/p", "s3cret",
                    "/tr", "http://timestamp.example.com", "/td", "SHA256", "a b.exe",
                },
                plan.Arguments("a b.exe")
            );
            Assert.AreEqual("p ***", plan.Redact("p s3cret"));
        }

        /// <summary>The Microsoft C runtime's argument splitting rules.</summary>
        private static List<string> SplitLine(string line)
        {
            var result = new List<string>();
            var current = new StringBuilder();
            bool quoted = false;
            bool started = false;

            for (int i = 0; i < line.Length; i++)
            {
                int slashes = 0;

                while (i < line.Length && line[i] == '\\')
                {
                    slashes++;
                    i++;
                }

                bool quote = i < line.Length && line[i] == '"';
                current.Append('\\', quote ? slashes / 2 : slashes);
                started |= slashes > 0;

                if (i >= line.Length)
                    break;

                if (quote && slashes % 2 == 0)
                {
                    quoted = !quoted;
                    started = true;
                }
                else if (line[i] == ' ' && !quoted)
                {
                    if (started)
                        result.Add(current.ToString());
                    current.Clear();
                    started = false;
                }
                else
                {
                    current.Append(line[i]);
                    started = true;
                }
            }

            if (started)
                result.Add(current.ToString());

            return result;
        }

        [Test]
        public void AnyArgumentListSurvivesQuoting()
        {
            const string alphabet = "a \"\\é";
            var random = new Random(2);

            for (int round = 0; round < 500; round++)
            {
                string[] values = Enumerable
                    .Range(0, random.Next(1, 4))
                    .Select(_ => new string(Enumerable
                        .Range(0, random.Next(0, 8))
                        .Select(i => alphabet[random.Next(alphabet.Length)])
                        .ToArray()))
                    .ToArray();

                CollectionAssert.AreEqual(values, SplitLine(CodeSigning.Join(values)));
            }
        }
    }
}
