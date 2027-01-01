using System.IO;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class ProjectPathsTests
    {
        private static readonly string[] Layouts = { "repo", "mono repo/client é/game" };

        private static string Root(string layout) =>
            Path.GetFullPath(Path.Combine(Path.GetTempPath(), "crepidoma-paths", layout));

        [TestCaseSource(nameof(Layouts))]
        public void RelativePathsResolveAgainstTheProject(string layout)
        {
            string root = Root(layout);

            Assert.AreEqual(
                Path.Combine(root, "out", "a.tsv"),
                ProjectPaths.Resolve(root, "out/a.tsv")
            );
            Assert.AreEqual(root, ProjectPaths.Resolve(Path.Combine(root, "x"), root));
        }

        [TestCaseSource(nameof(Layouts))]
        public void PathsInsideTheProjectAreShownRelative(string layout)
        {
            string root = Root(layout);
            string outside = Path.GetFullPath(Path.Combine(root, "..", "other.txt"));

            Assert.AreEqual("a/b.txt", ProjectPaths.Display(root, Path.Combine(root, "a", "b.txt")));
            Assert.AreEqual(outside.Replace('\\', '/'), ProjectPaths.Display(root, outside));
        }

        [TestCaseSource(nameof(Layouts))]
        public void AssetFoldersAreNormalized(string layout)
        {
            string root = Root(layout);

            Assert.AreEqual("Assets/Game", ProjectPaths.AssetFolder(root, "Assets\\Game\\"));
            Assert.AreEqual("Assets", ProjectPaths.AssetFolder(root, Path.Combine(root, "Assets")));
            Assert.AreEqual(
                "Packages/com.example.game",
                ProjectPaths.AssetFolder(root, "Packages/com.example.game")
            );
        }

        [TestCase("Library")]
        [TestCase("Assets/../Library")]
        [TestCase("..")]
        [TestCase("AssetsOther")]
        public void FoldersOutsideAssetsAndPackagesFail(string folder)
        {
            var error = Assert.Throws<UsageException>(
                () => ProjectPaths.AssetFolder(Root("repo"), folder)
            );

            StringAssert.Contains(folder, error.Message);
        }
    }
}
