using System;
using System.IO;
using System.Linq;

namespace Crepidoma.EditorTools
{
    /// <summary>Puts a file back byte for byte when disposed, if it was changed meanwhile.</summary>
    internal sealed class RestoredFile : IDisposable
    {
        private readonly string _path;
        private readonly byte[] _bytes;

        internal RestoredFile(string path)
        {
            _path = path;
            _bytes = File.ReadAllBytes(path);
        }

        public void Dispose()
        {
            if (!File.Exists(_path) || !File.ReadAllBytes(_path).SequenceEqual(_bytes))
                File.WriteAllBytes(_path, _bytes);
        }
    }
}
