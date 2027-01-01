using UnityEngine;

namespace Crepidoma.EditorTools.Tests
{
    /// <summary>A data asset with one reference, for the scan tests; never saved.</summary>
    internal sealed class Holder : ScriptableObject
    {
        public Object Target;
    }
}
