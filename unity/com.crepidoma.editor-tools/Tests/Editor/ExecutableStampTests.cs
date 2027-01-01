using System;
using System.IO;
using System.Linq;
using System.Text;
using NUnit.Framework;
using UnityEngine;

namespace Crepidoma.EditorTools.Tests
{
    public class ExecutableStampTests
    {
        private string _folder;

        [SetUp]
        public void SetUp()
        {
            _folder = Path.Combine(Path.GetTempPath(), "crepidoma exe é " + Guid.NewGuid());
            Directory.CreateDirectory(_folder);
        }

        [TearDown]
        public void TearDown() => Directory.Delete(_folder, true);

        /// <summary>A 64-bit PE with one code section, built by hand.</summary>
        private static byte[] Image(int signature = 0, int overlay = 0)
        {
            var bytes = new byte[0x400 + signature + overlay];

            void Put(int at, ulong value, int size)
            {
                for (int i = 0; i < size; i++)
                    bytes[at + i] = (byte)(value >> (8 * i));
            }

            Put(0x00, 0x5A4D, 2); // MZ
            Put(0x3C, 0x40, 4);
            Put(0x40, 0x4550, 4); // PE
            Put(0x44, 0x8664, 2); // x64
            Put(0x46, 1, 2); // sections
            Put(0x54, 240, 2); // optional header size
            Put(0x56, 0x22, 2);
            const int optional = 0x58;
            Put(optional, 0x20B, 2); // PE32+
            Put(optional + 4, 0x200, 4);
            Put(optional + 16, 0x1000, 4);
            Put(optional + 20, 0x1000, 4);
            Put(optional + 24, 0x140000000UL, 8);
            Put(optional + 32, 0x1000, 4);
            Put(optional + 36, 0x200, 4);
            Put(optional + 40, 6, 2);
            Put(optional + 48, 6, 2);
            Put(optional + 56, 0x2000, 4);
            Put(optional + 60, 0x200, 4);
            Put(optional + 68, 2, 2);
            Put(optional + 108, 16, 4);

            if (signature > 0)
            {
                Put(optional + 112 + 4 * 8, 0x400, 4);
                Put(optional + 112 + 4 * 8 + 4, (ulong)signature, 4);
            }

            const int section = optional + 240;
            Encoding.ASCII.GetBytes(".text").CopyTo(bytes, section);
            Put(section + 8, 0x200, 4);
            Put(section + 12, 0x1000, 4);
            Put(section + 16, 0x200, 4);
            Put(section + 20, 0x200, 4);
            Put(section + 36, 0x60000020, 4); // scrub:allow PE flags
            bytes[0x200] = 0xC3;
            return bytes;
        }

        private static string Refusal(byte[] image)
        {
            using var stream = new MemoryStream(image);
            return PeImage.Refusal(stream);
        }

        private static StampRequest Request() =>
            StampRequest.From(
                Arguments.Parse(
                    new[]
                    {
                        "--company", "Example Co", "--product", "Game", "--product-version", "1.2",
                    },
                    StampRequest.Options,
                    StampRequest.Flags
                )
            );

        private string Exe(byte[] image)
        {
            string path = Path.Combine(_folder, "Example Game.exe");
            File.WriteAllBytes(path, image);
            return path;
        }

        private string[] Files() => Directory.GetFiles(_folder).Select(Path.GetFileName).ToArray();

        [Test]
        public void AnUnsignedImageWithNothingAppendedCanBeStamped()
        {
            Assert.IsNull(Refusal(Image()));
        }

        [Test]
        public void ASignedImageIsRefused()
        {
            StringAssert.Contains("signed", Refusal(Image(signature: 16)));
        }

        [Test]
        public void DataPastTheLastSectionIsRefused()
        {
            StringAssert.Contains("after the last section", Refusal(Image(overlay: 8)));
        }

        [TestCase(0)]
        [TestCase(1)]
        [TestCase(0x40)]
        [TestCase(0x150)]
        public void AnythingElseIsRefused(int length)
        {
            StringAssert.Contains(
                "not a Windows executable", Refusal(Image().Take(length).ToArray())
            );
        }

        [TestCase(16, 0)]
        [TestCase(0, 8)]
        public void ARefusedExecutableIsNotTouched(int signature, int overlay)
        {
            byte[] image = Image(signature, overlay);
            string exe = Exe(image);

            var error = Assert.Throws<UsageException>(
                () => ExecutableStamp.Apply(exe, Request(), null)
            );

            StringAssert.Contains("Example Game.exe", error.Message);
            CollectionAssert.AreEqual(image, File.ReadAllBytes(exe));
            CollectionAssert.AreEqual(new[] { "Example Game.exe" }, Files());
        }

        [Test]
        public void StampingReplacesTheFileAndLeavesNoCopy()
        {
            Assume.That(Application.platform, Is.EqualTo(RuntimePlatform.WindowsEditor));
            string exe = Exe(Image());

            ExecutableStamp.Apply(exe, Request(), null);

            string text = Encoding.Unicode.GetString(File.ReadAllBytes(exe));
            StringAssert.Contains("Example Co", text);
            CollectionAssert.AreEqual(new[] { "Example Game.exe" }, Files());
        }

        [Test]
        public void AFailedSigningLeavesTheOriginalAsItWas()
        {
            Assume.That(Application.platform, Is.EqualTo(RuntimePlatform.WindowsEditor));
            byte[] image = Image();
            string exe = Exe(image);
            string notATool = Path.Combine(_folder, "signtool.exe");
            File.WriteAllText(notATool, "not a program");
            var plan = new SigningPlan(
                notATool, "c.pfx", "fake pass word", "http://timestamp.example.com"
            );

            var error = Assert.Throws<InvalidOperationException>(
                () => ExecutableStamp.Apply(exe, Request(), plan)
            );

            StringAssert.DoesNotContain("fake pass word", error.ToString());
            CollectionAssert.AreEqual(image, File.ReadAllBytes(exe));
            CollectionAssert.AreEquivalent(new[] { "Example Game.exe", "signtool.exe" }, Files());
        }
    }
}
