using System;
using System.IO;
using NUnit.Framework;

namespace Crepidoma.EditorTools.Tests
{
    public class ProfileIsolationTests
    {
        private string _file;

        [SetUp]
        public void SetUp()
        {
            _file = Path.Combine(Path.GetTempPath(), "crepidoma é " + Guid.NewGuid() + ".asset");
            File.WriteAllBytes(_file, new byte[] { 1, 2, 3 });
        }

        [TearDown]
        public void TearDown() => File.Delete(_file);

        [Test]
        public void AFileIsPutBackByteForByteAfterAnException()
        {
            Assert.Throws<InvalidOperationException>(() =>
            {
                using (new RestoredFile(_file))
                {
                    File.WriteAllBytes(_file, new byte[] { 9 });
                    throw new InvalidOperationException("boom");
                }
            });

            CollectionAssert.AreEqual(new byte[] { 1, 2, 3 }, File.ReadAllBytes(_file));
        }

        [Test]
        public void AnUnchangedFileIsNotRewritten()
        {
            var written = new DateTime(2001, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            File.SetLastWriteTimeUtc(_file, written);

            new RestoredFile(_file).Dispose();

            Assert.AreEqual(written, File.GetLastWriteTimeUtc(_file));
        }

        [Test]
        public void TheSavedActiveProfileIsNotPartOfTheContent()
        {
            const string first = "%YAML 1.1\n  m_ActiveProfileId: 000000\n  m_MaxRequests: 3\n";
            const string second = "%YAML 1.1\n  m_ActiveProfileId: 111111\n  m_MaxRequests: 3\n";
            const string third = "%YAML 1.1\n  m_ActiveProfileId: 000000\n  m_MaxRequests: 4\n";

            Assert.AreEqual(
                ContentStamp.WithoutActiveProfile(first),
                ContentStamp.WithoutActiveProfile(second.Replace("\n", "\r\n"))
            );
            Assert.AreNotEqual(
                ContentStamp.WithoutActiveProfile(first),
                ContentStamp.WithoutActiveProfile(third)
            );
        }
    }
}
