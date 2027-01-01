using NUnit.Framework;
using UnityEditor;

namespace Crepidoma.EditorTools.Tests
{
    public class BuildRequestTests
    {
        private static BuildRequest Parse(params string[] line) => BuildRequest.Parse(line);

        private static string Refusal(params string[] line) =>
            Assert.Throws<UsageException>(() => Parse(line)).Message;

        private static string Rejected(string target, string output, params string[] more)
        {
            var line = new System.Collections.Generic.List<string>
            {
                "--target", target, "--output", output,
            };
            line.AddRange(more);
            return Refusal(line.ToArray());
        }

        [Test]
        public void ReadsEveryInput()
        {
            BuildRequest request = Parse(
                "--target", "standalonewindows64", "--output", "out/Game.exe",
                "--backend", "il2cpp", "--scene", "Assets/A.unity", "--scene", "Assets/B.unity",
                "--define", "ONE;TWO", "--development"
            );

            Assert.AreEqual(BuildTarget.StandaloneWindows64, request.Target);
            Assert.AreEqual(ScriptingImplementation.IL2CPP, request.Backend);
            CollectionAssert.AreEqual(new[] { "Assets/A.unity", "Assets/B.unity" }, request.Scenes);
            CollectionAssert.AreEqual(new[] { "ONE", "TWO" }, request.Defines);
            Assert.IsTrue(request.Development);
            Assert.IsNull(request.Stamp);
        }

        [Test]
        public void TargetAndOutputAreRequired()
        {
            StringAssert.Contains("--target", Refusal("--output", "x"));
            StringAssert.Contains("--output", Refusal("--target", "StandaloneLinux64"));
        }

        [TestCase("19")]
        [TestCase("NoTarget")]
        [TestCase("Amiga")]
        public void TargetMustBeABuildTargetName(string target)
        {
            StringAssert.Contains("--target", Rejected(target, "x"));
        }

        [Test]
        public void UnknownBackendFails()
        {
            StringAssert.Contains(
                "--backend", Rejected("StandaloneLinux64", "x", "--backend", "jit")
            );
        }

        [Test]
        public void WindowsOutputMustBeAnExe()
        {
            StringAssert.Contains(".exe", Rejected("StandaloneWindows64", "out/Game"));
        }

        [Test]
        public void StampInputsNeedTheStampFlag()
        {
            StringAssert.Contains(
                "--stamp", Rejected("StandaloneWindows64", "x.exe", "--company", "Example")
            );
        }

        [Test]
        public void StampNeedsCompanyAndProduct()
        {
            StringAssert.Contains(
                "--product",
                Rejected("StandaloneWindows64", "x.exe", "--stamp", "--company", "Example")
            );
        }

        [Test]
        public void StampIsForWindowsTargetsOnly()
        {
            StringAssert.Contains(
                "--stamp",
                Rejected(
                    "StandaloneLinux64", "x",
                    "--stamp", "--company", "Example", "--product", "Game"
                )
            );
        }

        [Test]
        public void SummaryIsOneLine()
        {
            string line = BuildSummary.Line(
                "ok", BuildTarget.StandaloneLinux64, "Mono2x", 3 * 1048576UL, 12.34, 0, 2, "out/x"
            );

            Assert.AreEqual(
                "build ok: target StandaloneLinux64, backend Mono2x, size 3.0 MB, time 12.3 s, "
                    + "errors 0, warnings 2, output out/x",
                line
            );
        }
    }
}
