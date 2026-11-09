# MotionBeat 系统架构

状态：已实现（真机链路见 _work/README.md 的验证记录）

## 数据路径

黄山派 IMU
-> 板端采样及预处理
-> BLE
-> PC Bridge
-> Unity
-> 动作匹配及评分
-> 游戏反馈

## 模块边界
固件负责设备采集和本地交互。
PC Bridge 负责 BLE 连接管理。
Unity 负责游戏运行与表现。
协议字段和时间同步机制待预研确认。
