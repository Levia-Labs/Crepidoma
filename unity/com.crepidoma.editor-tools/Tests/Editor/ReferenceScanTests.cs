using System.Collections.Generic;
using NUnit.Framework;
using UnityEngine;

namespace Crepidoma.EditorTools.Tests
{
    public class ReferenceScanTests
    {
        private readonly List<Object> _made = new List<Object>();

        [TearDown]
        public void TearDown()
        {
            foreach (Object made in _made)
                if (made)
                    Object.DestroyImmediate(made);

            _made.Clear();
        }

        private T Made<T>(T made)
            where T : Object
        {
            _made.Add(made);
            return made;
        }

        [Test]
        public void DataAssetsAndTheirSubAssetsAreRead()
        {
            var holder = Made(ScriptableObject.CreateInstance<Holder>());
            holder.name = "data";
            holder.Target = Made(new Texture2D(1, 1));
            var findings = new List<string>();
            ReferenceScan.InspectAsset(new Object[] { holder }, "x.asset", findings);
            CollectionAssert.IsEmpty(findings);

            Object.DestroyImmediate(holder.Target);
            ReferenceScan.InspectAsset(new Object[] { holder, null }, "x.asset", findings);

            CollectionAssert.AreEquivalent(
                new[]
                {
                    "x.asset: data Holder.Target: missing reference",
                    "x.asset: sub-asset 1: missing script",
                },
                findings
            );
        }

        [Test]
        public void AMaterialThatLostItsTextureIsFound()
        {
            var material = Made(new Material(Shader.Find("Unlit/Texture")));
            var texture = Made(new Texture2D(1, 1));
            material.SetTexture("_MainTex", texture);
            Object.DestroyImmediate(texture);
            var findings = new List<string>();

            ReferenceScan.InspectAsset(new Object[] { material }, "x.mat", findings);

            Assert.AreEqual(1, findings.Count, string.Join("\n", findings));
            StringAssert.StartsWith("x.mat: ", findings[0]);
            StringAssert.EndsWith("missing reference", findings[0]);
        }

        [Test]
        public void AnObjectHeldOnlyByTheHierarchyIsRead()
        {
            var root = Made(new GameObject("root"));
            var material = Made(new Material(Shader.Find("Unlit/Texture")));
            var texture = Made(new Texture2D(1, 1));
            material.SetTexture("_MainTex", texture);
            root.AddComponent<MeshRenderer>().sharedMaterial = material;
            Object.DestroyImmediate(texture);
            var findings = new List<string>();

            ReferenceScan.Inspect(root, "x.prefab", findings);

            Assert.AreEqual(1, findings.Count, string.Join("\n", findings));
        }

        [TestCase("Assets/A.prefab", false, false, AssetKind.Prefab)]
        [TestCase("Assets/A.unity", false, true, AssetKind.Scene)]
        [TestCase("Assets/A.asset", true, false, AssetKind.Data)]
        [TestCase("Assets/A.spriteatlasv2", false, true, AssetKind.Data)]
        [TestCase("Assets/A.png", false, false, AssetKind.Skipped)]
        public void AssetsAreReadByWhatTheyHold(
            string path,
            bool native,
            bool yaml,
            object expected
        )
        {
            Assert.AreEqual(expected, ReferenceScan.Kind(path, native, yaml));
        }

        [Test]
        public void TheSummaryNamesWhatWasNotScanned()
        {
            var skipped = new[] { "Assets/a.png", "Assets/b.PNG", "Assets/c.cs", "Assets/LICENSE" };

            CommandResult result = ReferenceScan.Verdict(1, 2, 3, new List<string>(), skipped);

            Assert.AreEqual(0, result.ExitCode);
            Assert.AreEqual(
                "references ok: 1 prefabs, 2 scenes, 3 other assets, findings 0; not scanned: "
                    + "2 .png, 1 .cs, 1 without extension, import settings",
                result.Summary
            );
        }

        [Test]
        public void OnlyUnreadableFilesCountAsNothingChecked()
        {
            CommandResult result = ReferenceScan.Verdict(
                0, 0, 0, new List<string>(), new[] { "Assets/a.png" }
            );

            Assert.AreEqual(1, result.ExitCode);
            StringAssert.Contains("nothing was checked", result.Summary);
        }
    }
}
