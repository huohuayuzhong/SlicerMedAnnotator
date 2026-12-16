# Contributing

[中文](#中文) · [Test instructions](docs/en/testing.md) · [Research data format](docs/en/format.md)

## Reproduce an issue

Open an [issue](https://github.com/huohuayuzhong/SlicerMedAnnotator/issues) in English or Chinese. Include the MedAnnotator and Slicer versions, OS, workbench language, installation method, practice task number, actions, expected result and observed result. If it happens only on a particular grid, provide synthetic dimensions, orientation and spacing.

**Keep patient data private.** Use synthetic images and labels only. Remove local paths, names and identifiers from excerpts. Never upload a real study, a task bundle, a Slicer scene or a full diagnostic log. For a private security report, contact huangyechong@sensecare.com with a minimal description and no sensitive attachments.

## Submit a change

1. Start a focused branch from `main`. Describe the user-visible effect and add a regression test. Run the portable suite and any relevant Slicer tests.
2. Write interface strings in English and add Simplified Chinese translations in `MedAnnotator/MedAnnotatorLib/zh_CN.py`. Use `tr` with format arguments. Keep user text, template IDs, class IDs and saved values independent of the display language.
3. Keep the extension usable offline with Slicer’s bundled libraries. Keep sample data reproducible using `tools/make_examples.py`. Include only content you can license under [Apache-2.0](LICENSE.txt).
4. Change both sets of guides under `docs/en` and `docs/zh`. Run `python tools/build_docs.py` with markdown-it-py installed and include the regenerated offline pages. Check that links, examples and screenshots agree with the UI.
5. In the pull request describe the tests you ran, any limitations and changes to file compatibility. Preserve v1 readers or add an explicit version and migration guidance for breaking changes.

## 中文

[测试说明](docs/zh/testing.md) · [标注包解析](docs/zh/format.md)

### 反馈问题

可用中文或英文[提交问题](https://github.com/huohuayuzhong/SlicerMedAnnotator/issues)。请写明插件与 Slicer 版本、操作系统、界面语言、安装方式、练习编号、步骤、预期和实际结果。只在特定网格出现时，可用合成数据描述尺寸、方向和间距。

**请保护患者隐私。** 只使用合成影像和标签。日志片段请先删除本机路径、姓名和标识符。不要上传真实检查、标注包、Slicer 场景或完整日志。安全问题可简述后发送至 huangyechong@sensecare.com，请勿附带敏感文件。

### 提交改动

1. 从 `main` 新建分支，一次聚焦一个问题。说明用户会看到的变化，补上回归测试，并执行独立测试和相关的 Slicer 测试。
2. 界面文案以英文为源，在 `MedAnnotator/MedAnnotatorLib/zh_CN.py` 添加中文。用 `tr` 和格式参数，不要翻译用户输入、模板 ID、类别 ID 或已保存的字段值。
3. 运行时使用 Slicer 自带库，保留离线能力。示例应可用 `tools/make_examples.py` 重新生成。只提交有权按 [Apache-2.0](LICENSE.txt) 发布的内容。
4. 同时更新 `docs/en` 和 `docs/zh`。在安装 markdown-it-py 后运行 `python tools/build_docs.py`，把生成的帮助页一并提交。核对链接、截图和示例。
5. 在合并请求中说明测试范围、限制和文件兼容性。保留 v1 的读取能力。若有破坏性变更，请使用新版本号并写明迁移方法。
