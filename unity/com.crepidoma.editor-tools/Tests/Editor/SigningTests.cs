using System;
using System.IO;
using System.Linq;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class SigningTests
    {
        private const string Thumbprint = "0123456789ABCDEF0123456789ABCDEF01234567";

        private string _folder;

        [SetUp]
        public void SetUp()
        {
            _folder = Path.Combine(Path.GetTempPath(), "crepidoma sign é " + Guid.NewGuid());
            Directory.CreateDirectory(_folder);
            File.WriteAllText(Path.Combine(_folder, "signtool.exe"), "not a program");
        }

        [TearDown]
        public void TearDown() => Directory.Delete(_folder, true);

        private static StampRequest Request(params string[] extra) =>
            StampRequest.From(
                Arguments.Parse(
                    new[] { "--company", "Example Co", "--product", "Game" }.Concat(extra).ToArray(),
                    StampRequest.Options,
                    StampRequest.Flags
                )
            );

        private static StampRequest Stored(params string[] extra) =>
            Request(
                new[]
                {
                    "--certificate-thumbprint", "01 23 45 67 89 ab cd ef 01 23 45 67 89 ab cd ef 01 23 45 67",
                    "--timestamp-url", "http://timestamp.example.com", "--signtool", "signtool.exe",
                }.Concat(extra).ToArray()
            );

        /// <summary>Every way a password can be written down on its way to a process.</summary>
        private static string[] Forms(string password)
        {
            string quoted = CodeSigning.Join(new[] { password });
            string escaped = password.Replace("\\", "\\\\").Replace("\"", "\\\"");

            return new[] { password, quoted, escaped, "\"" + escaped + "\"" };
        }

        private static void AssertHidden(string password, string text)
        {
            foreach (string form in Forms(password))
                StringAssert.DoesNotContain(form, text);
        }

        [Test]
        public void NoFormOfThePasswordSurvivesRedaction()
        {
            const string alphabet = "ab \"\\";
            var random = new Random(3);

            for (int round = 0; round < 500; round++)
            {
                // A fixed head and tail keep the password from matching the text around it.
                string password = "Q" + new string(Enumerable
                    .Range(0, random.Next(0, 8))
                    .Select(i => alphabet[random.Next(alphabet.Length)])
                    .ToArray()) + "Z";
                var plan = new SigningPlan("t", "c.pfx", password, "u");
                string line = CodeSigning.Join(plan.Arguments("x.exe"));
                string text = string.Join(" | ", Forms(password)) + " | " + line;

                AssertHidden(password, plan.Redact(text));
            }
        }

        [Test]
        public void AToolThatCannotStartSaysNothingOfThePassword()
        {
            const string password = "fake \"pass\\ word\\";
            var plan = new SigningPlan(
                Path.Combine(_folder, "signtool.exe"), "c.pfx", password, "u"
            );

            var error = Assert.Throws<InvalidOperationException>(
                () => CodeSigning.Sign(plan, "x.exe")
            );

            AssertHidden(password, error.ToString());
            Assert.IsNull(error.InnerException);
        }

        [Test]
        public void AStoreCertificateSignsWithoutAPassword()
        {
            SigningPlan plan = CodeSigning.Prepare(Stored(), _folder, _ => null);

            CollectionAssert.AreEqual(
                new[]
                {
                    "sign", "/fd", "SHA256", "/sha1", Thumbprint,
                    "/tr", "http://timestamp.example.com", "/td", "SHA256", "x.exe",
                },
                plan.Arguments("x.exe")
            );
            Assert.AreEqual("text", plan.Redact("text"));
        }

        [Test]
        public void TheMachineStoreIsAskedFor()
        {
            SigningPlan plan = CodeSigning.Prepare(
                Stored("--certificate-machine-store"), _folder, _ => null
            );

            CollectionAssert.Contains(plan.Arguments("x.exe"), "/sm");
        }

        [TestCase("--certificate", "c.pfx")]
        [TestCase("--certificate-password-env", "V")]
        public void AStoreCertificateTakesNoFileInputs(string name, string value)
        {
            Assert.Throws<UsageException>(() => Stored(name, value));
        }

        [TestCase("zz")]
        [TestCase("0123456789")]
        public void AThumbprintIsFortyHexDigits(string text)
        {
            var error = Assert.Throws<UsageException>(
                () => Request("--certificate-thumbprint", text, "--timestamp-url", "u")
            );

            StringAssert.Contains("--certificate-thumbprint", error.Message);
        }

        [Test]
        public void TheMachineStoreNeedsAThumbprint()
        {
            var error = Assert.Throws<UsageException>(() => Request("--certificate-machine-store"));

            StringAssert.Contains("--certificate-thumbprint", error.Message);
        }
    }
}
