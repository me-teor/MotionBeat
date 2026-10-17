# C2 — IMU 连续流预处理（实验版）

## 已实现

- 保留原始样本，输出加速度（g）及角速度（deg/s）的时间自适应 EMA 滤波结果。
- 对非有限 IMU 读数、设备混用、重复/乱序序号、倒退时间戳进行拒绝。
- 时间戳间隔或序号出现缺口时，显式报告并重新初始化滤波状态。
- 支持 `uint32` 采样序号自然回绕；新 BLE 会话必须主动 `reset()`。
- 一个设备/一个连接会话分配一个 `IMUStreamProcessor` 实例。

## 不应误称为已经实现

- 尚未完成重力去除、姿态估计、坐标变换、动作分段与手势识别。
- EMA 时间常数（60 ms / 40 ms）及最大允许间隔（120 ms）属于起始实验值，未经实机调参。
- 采样序号假定每一帧递增；若 BLE 报文聚合多个样本，需先约定序号语义。
- 滤波器目前不是线程安全的，输入流需按设备和时间有序。

## 验证

```powershell
cmake -S algorithms/cpp -B algorithms/cpp/build
cmake --build algorithms/cpp/build --config Debug
ctest --test-dir algorithms/cpp/build -C Debug --output-on-failure
```

以上命令只验证主机端算法，不表示已通过黄山派实机验收。
