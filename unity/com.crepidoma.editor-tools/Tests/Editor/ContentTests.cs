using System;
using System.Collections.Generic;
using System.IO;
using NUnit.Framework;
using UnityEngine;

namespace Crepidoma.EditorTools.Tests
{
    public class ContentTests
    {
        [Test]
        public void MarkerTimesFollowTheSampleTree()
        {
            // a(10) holds b(6) and d(1); b holds c(4). The counts are of all descendants.
            var samples = new[]
            {
                new Sample("a", 10f, 3),
                new Sample("b", 6f, 1),
                new Sample("c", 4f, 0),
                new Sample("d", 1f, 0),
            };

            Dictionary<string, MarkerRow> rows = MarkerAccumulator.Accumulate(samples);

            Assert.AreEqual(3f, rows["a"].Self, 1e-4f);
            Assert.AreEqual(2f, rows["b"].Self, 1e-4f);
            Assert.AreEqual(4f, rows["c"].Self, 1e-4f);
            Assert.AreEqual(1f, rows["d"].Self, 1e-4f);
            Assert.AreEqual(10f, rows["a"].Total, 1e-4f);
        }

        [Test]
        public void RepeatedMarkersAddUp()
        {
            var rows = MarkerAccumulator.Accumulate(
                new[] { new Sample("a", 1f, 0), new Sample("a", 2f, 0) }
            );

            Assert.AreEqual(2, rows["a"].Calls);
            Assert.AreEqual(3f, rows["a"].Total, 1e-4f);
        }

        [Test]
        public void MarkerNamesCannotBreakTheColumns()
        {
            Assert.AreEqual("a b c", MarkerAccumulator.Cell("a\tb\nc"));
        }

        [Test]
        public void ContentStampIsCurrentOnlyWithTheSameKeyAndACatalog()
        {
            string folder = Path.Combine(Path.GetTempPath(), "crepidoma é " + Guid.NewGuid());
            string output = Path.Combine(folder, "content dir");
            string stamp = Path.Combine(folder, "state", "content.stamp");
            string key = ContentStamp.Combine(new[] { "a", "b" }, "salt");
            string reordered = ContentStamp.Combine(new[] { "b", "a" }, "salt");

            try
            {
                ContentStamp.Write(stamp, key);
                Assert.IsFalse(ContentStamp.IsCurrent(stamp, key, output));
                Directory.CreateDirectory(output);
                File.WriteAllText(Path.Combine(output, "catalog_0.bin"), "");
                Assert.IsTrue(ContentStamp.IsCurrent(stamp, key, output));
                Assert.IsFalse(ContentStamp.IsCurrent(stamp, reordered, output));
            }
            finally
            {
                Directory.Delete(folder, true);
            }
        }

        [Test]
        public void ScanReportsADanglingReferenceAndNothingElse()
        {
            var root = new GameObject("root");
            var child = new GameObject("child");
            child.transform.SetParent(root.transform);
            var renderer = child.AddComponent<MeshRenderer>();
            var material = new Material(Shader.Find("Hidden/InternalErrorShader"));
            renderer.sharedMaterial = material;

            try
            {
                var findings = new List<string>();
                ReferenceScan.Inspect(root, "x.prefab", findings);
                CollectionAssert.IsEmpty(findings);

                UnityEngine.Object.DestroyImmediate(material);
                ReferenceScan.Inspect(root, "x.prefab", findings);
                Assert.AreEqual(1, findings.Count, string.Join("\n", findings));
                StringAssert.StartsWith(
                    "x.prefab: root/child MeshRenderer.m_Materials", findings[0]
                );
                StringAssert.EndsWith("missing reference", findings[0]);
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(root);
            }
        }
    }
}
