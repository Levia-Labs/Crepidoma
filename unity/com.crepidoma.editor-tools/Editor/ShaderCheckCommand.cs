using System;
using System.Collections.Generic;
using UnityEditor;
using UnityEditor.Rendering;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace Crepidoma.EditorTools
{
    /// <summary>
    /// Compiles every shader and compute shader of the given folders for the editor's graphics
    /// API: <c>-executeMethod Crepidoma.EditorTools.ShaderCheckCommand.Run --folder Assets/X
    /// [--folder ...] [--keywords] [--report FILE]</c>, without <c>-nographics</c>. Unity compiles
    /// a program only when its pass is first bound, so every pass is bound on a throwaway
    /// material; <c>--keywords</c> also binds with each local keyword on alone. Keyword
    /// combinations and other platforms are not compiled. Nothing is saved.
    /// </summary>
    public static class ShaderCheckCommand
    {
        public static void Run() => CommandRunner.Run("shaders", Execute);

        public static CommandResult Execute(string[] commandLine)
        {
            Arguments arguments = Arguments.Parse(
                commandLine,
                new[] { "folder", "report" },
                new[] { "keywords" }
            );
            string[] folders = ProjectPaths.Folders(arguments);

            if (SystemInfo.graphicsDeviceType == GraphicsDeviceType.Null)
                throw new UsageException("no graphics device: run without -nographics");

            var issues = new List<ShaderIssue>();
            bool asynchronous = ShaderUtil.allowAsyncCompilation;
            ShaderUtil.allowAsyncCompilation = false;
            CommandResult result;

            try
            {
                int shaders = CheckShaders(folders, arguments.Flag("keywords"), issues);
                int computes = CheckComputes(folders, issues);
                result = ShaderReport.Verdict(shaders, computes, ShaderReport.Distinct(issues));
            }
            finally
            {
                ShaderUtil.allowAsyncCompilation = asynchronous;
            }

            result.ReportPath = ProjectPaths.ReportPath(arguments);
            return result;
        }

        private static int CheckShaders(string[] folders, bool keywords, List<ShaderIssue> issues)
        {
            int count = 0;

            foreach (string guid in AssetDatabase.FindAssets("t:Shader", folders))
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                var shader = AssetDatabase.LoadAssetAtPath<Shader>(path);

                if (!shader)
                {
                    issues.Add(new ShaderIssue(path, 0, "cannot be loaded", "", true));
                    continue;
                }

                Bind(shader, keywords);
                int before = issues.Count;
                Add(ShaderUtil.GetShaderMessages(shader), path, issues);

                if (
                    ShaderUtil.ShaderHasError(shader)
                    && !issues.GetRange(before, issues.Count - before).Exists(i => i.IsError)
                )
                    issues.Add(
                        new ShaderIssue(
                            path,
                            0,
                            "shader has errors but the compiler named none",
                            "",
                            true
                        )
                    );

                count++;
            }

            return count;
        }

        private static int CheckComputes(string[] folders, List<ShaderIssue> issues)
        {
            int count = 0;

            foreach (string guid in AssetDatabase.FindAssets("t:ComputeShader", folders))
            {
                string path = AssetDatabase.GUIDToAssetPath(guid);
                var compute = AssetDatabase.LoadAssetAtPath<ComputeShader>(path);

                if (!compute)
                {
                    issues.Add(new ShaderIssue(path, 0, "cannot be loaded", "", true));
                    continue;
                }

                Add(ShaderUtil.GetComputeShaderMessages(compute), path, issues);
                count++;
            }

            return count;
        }

        private static void Bind(Shader shader, bool eachKeyword)
        {
            var material = new Material(shader) { hideFlags = HideFlags.HideAndDontSave };

            try
            {
                BindPasses(material);

                if (!eachKeyword)
                    return;

                foreach (LocalKeyword keyword in shader.keywordSpace.keywords)
                {
                    material.SetKeyword(keyword, true);
                    BindPasses(material);
                    material.SetKeyword(keyword, false);
                }
            }
            finally
            {
                Object.DestroyImmediate(material);
            }
        }

        private static void BindPasses(Material material)
        {
            for (int pass = 0; pass < material.passCount; pass++)
                material.SetPass(pass);
        }

        private static void Add(ShaderMessage[] messages, string asset, List<ShaderIssue> issues)
        {
            string root = ProjectPaths.Root;

            foreach (ShaderMessage message in messages)
            {
                string file = ShaderReport.Normalize(message.file, root);
                issues.Add(
                    new ShaderIssue(
                        file.Length > 0 ? file : asset,
                        message.line,
                        message.message,
                        message.platform.ToString(),
                        message.severity == ShaderCompilerMessageSeverity.Error
                    )
                );
            }
        }
    }
}
