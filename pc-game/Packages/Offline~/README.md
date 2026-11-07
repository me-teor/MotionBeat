# 离线测试依赖

此目录保存本机 Unity 2022.3.62f3c1 安装程序自带的原始包压缩文件：

- `com.unity.test-framework-1.1.33.tgz`
- `com.unity.ext.nunit-1.0.6.tgz`

来源为 Editor/Data/Resources/PackageManager/Editor。原始包中的版权及许可证文件原样保留。manifest 使用本地文件引用，避免首次导入为了安装测试依赖访问网络。Unity UI 和引擎模块使用编辑器内置的 1.0.0 版本。

更换测试包时同时更新 manifest、packages-lock 和验证记录；不要只替换同名压缩文件。
