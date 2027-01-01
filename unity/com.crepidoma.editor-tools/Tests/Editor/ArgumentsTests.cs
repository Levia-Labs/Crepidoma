using System;
using System.Collections.Generic;
using System.Linq;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class ArgumentsTests
    {
        private static readonly string[] Options = { "output", "define", "min-ms" };
        private static readonly string[] Flags = { "development" };

        private static Arguments Parse(params string[] line) =>
            Arguments.Parse(line, Options, Flags);

        [Test]
        public void ReadsValuesAndFlagsAndSkipsUnityArguments()
        {
            Arguments a = Parse(
                "Unity", "-batchmode", "-projectPath", "a b", "--output", "out dir/x", "--development"
            );

            Assert.AreEqual("out dir/x", a.Required("output"));
            Assert.IsTrue(a.Flag("development"));
            Assert.IsNull(a.Optional("min-ms"));
        }

        [Test]
        public void InlineValueMayStartWithADash()
        {
            Assert.AreEqual("-1", Parse("--min-ms=-1").Required("min-ms"));
        }

        [Test]
        public void MissingRequiredArgumentIsNamed()
        {
            var error = Assert.Throws<UsageException>(() => Parse().Required("output"));

            StringAssert.Contains("--output", error.Message);
        }

        [TestCase("--output")]
        [TestCase("--output", "-quit")]
        [TestCase("--output=")]
        public void MissingValueIsNamed(params string[] line)
        {
            var error = Assert.Throws<UsageException>(() => Parse(line));

            StringAssert.Contains("--output", error.Message);
        }

        [Test]
        public void UnknownArgumentIsNamedWithoutItsValue()
        {
            var error = Assert.Throws<UsageException>(() => Parse("--password=visibly-fake"));

            StringAssert.Contains("--password", error.Message);
            StringAssert.DoesNotContain("visibly-fake", error.Message);
        }

        [Test]
        public void FlagTakesNoValue()
        {
            Assert.Throws<UsageException>(() => Parse("--development=yes"));
        }

        [Test]
        public void SingleValueGivenTwiceFails()
        {
            Arguments a = Parse("--output", "a", "--output", "b");

            Assert.Throws<UsageException>(() => a.Optional("output"));
        }

        [Test]
        public void RepeatedAndSeparatedValuesAccumulate()
        {
            Arguments a = Parse("--define", "A;B", "--define", "C,D");

            CollectionAssert.AreEqual(new[] { "A", "B", "C", "D" }, a.Split("define"));
        }

        [Test]
        public void RequiredListFailsWhenAbsent()
        {
            Assert.Throws<UsageException>(() => Parse().RequiredAll("define"));
        }

        [Test]
        public void NumbersUseTheInvariantCulture()
        {
            Assert.AreEqual(0.5f, Parse("--min-ms", "0.5").Number("min-ms", 0f));
            Assert.AreEqual(2f, Parse().Number("min-ms", 2f));
            Assert.Throws<UsageException>(() => Parse("--min-ms", "x").Number("min-ms", 0f));
        }

        [Test]
        public void AnyListOfValuesRoundTrips()
        {
            const string alphabet = "ab =/\\\"':.-é";
            var random = new Random(1);

            for (int round = 0; round < 500; round++)
            {
                List<string> values = Enumerable
                    .Range(0, random.Next(1, 5))
                    .Select(_ => "v" + new string(Enumerable
                        .Range(0, random.Next(0, 8))
                        .Select(i => alphabet[random.Next(alphabet.Length)])
                        .ToArray()))
                    .ToList();
                var line = new List<string> { "-batchmode" };

                foreach (string value in values)
                    line.AddRange(
                        random.Next(2) == 0
                            ? new[] { "--output", value }
                            : new[] { "--output=" + value }
                    );

                Arguments a = Arguments.Parse(line, Options, Flags);
                CollectionAssert.AreEqual(values, a.All("output"));
            }
        }
    }
}
