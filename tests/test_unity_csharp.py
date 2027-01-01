import unity_csharp as csharp

SOURCE = """
using NUnit.Framework;
namespace Game
{
    namespace Tests
    {
        [TestFixture] public class SameLine { }
        class NoModifier { [Test] public void A() { } }
        internal sealed class Internal : Base
        {
            [Category("x"), Test] public void B() => Assert.Pass();
        }
        public class Outer
        {
            public class Inner { [Test] public void C() { } }
            class Stub { }
        }
        class Helper { }
        public abstract class Shared { [Test] public void D() { } }
    }
    // public class Commented { }
    /* public class Blocked { } */
    public class Later
    {
        string text = "public class Quoted {";
        void M<T>() where T : class { }
    }
}
namespace Other { [TestFixture] class Marked { } }
"""


def test_fixtures_are_found_however_they_are_written():
    assert csharp.fixtures(SOURCE, r"\w+") == [
        "Game.Tests.SameLine",
        "Game.Tests.NoModifier",
        "Game.Tests.Internal",
        "Game.Tests.Outer",
        "Game.Tests.Outer+Inner",
        "Game.Later",
        "Other.Marked",
    ]


def test_file_scoped_namespace_and_pattern():
    source = (
        "namespace A.B;\n\nclass XTests { [UnityTest] public void T() { } }\npublic class Y { }\n"
    )
    assert csharp.fixtures(source, r"\w+") == ["A.B.XTests", "A.B.Y"]
    assert csharp.fixtures(source, r"\w+Tests") == ["A.B.XTests"]
    assert csharp.has_tests(source)
    assert not csharp.has_tests("public class Y { int[] Test; // [Test]\n }")
