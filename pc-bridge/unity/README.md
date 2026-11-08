# 交给 A 的通信与房间成员组件

这个目录属于 D 分工。只将本目录的 `.cs` 文件复制到 A 现有 Unity 工程，例如 `Assets/MotionBeatCommunication/`；不要复制 tests/dotnet/ 的 UnityStubs。这里没有场景、UI、排行榜、音乐播放器或动作评分实现。

## 文件

| 文件 | 用途 |
| --- | --- |
| BridgeMessages.cs | JsonUtility 的公开字段 DTO，与 Python JSON 接口一致 |
| MotionBeatClient.cs | TCP 收发、请求关联、时钟估计、有界事件队列与主线程 Pump |
| MotionBeatConnection.cs | MonoBehaviour 接入壳；Update 中派发事件，销毁时关闭连接 |
| RoomModel.cs | 设备/玩家映射、加入准备退出恢复、输入时间与动作事件去重 |
| RoomManager.cs | 房间模型与通信客户端的适配；向 A 提交控制请求，向 C 发布数据 |

目标为 Windows Unity 桌面工程，源码使用 C# 8 可用语法和常见 .NET API。当前通过 .NET 10 SDK 编译及本地互通，实际 Unity Editor/目标构建仍须 A 导入后验证；编译替身不证明引擎生命周期已通过。

## 场景接入

1. Python 端启动 `python -m bridge serve --simulate`，使用两个虚拟手表联调。
2. 在 A 现有场景中的一个 GameObject 添加 MotionBeatConnection 和 RoomManager，绑定 Connection 引用，端口默认 17890。
3. Connection 可自动连接，也可以关闭 AutoConnect 后由 A 调用 ConnectAsync。事件由 Update 派发，不在后台线程修改 Unity 对象。
4. A 通过 `Connection.Client.RequestAsync("scan.start")` 获取设备，再用 discovery_id 调用 device.connect。房间模块处理 device.ready，不自动替玩家加入。
5. PC UI 调用 JoinAsync(deviceId)、SetReadyAsync(deviceId,true)、LeaveAsync(deviceId)。手表同类操作进入同一个 RoomModel。

## 开始 暂停 继续由 A 决定

订阅 `RoomManager.GameControlRequested`，将 START/PAUSE/RESUME 转给 A 已有的游戏流程；RoomManager 不播放音乐，也不会收到 START 就自动进入 PLAYING。

| A 已决定的操作 | D 提供的方法 | A 仍需完成的工作 |
| --- | --- | --- |
| 开局准备 | await PrepareStartAsync() | 选择歌曲，安排已有音乐系统；失败时取消或调整参赛名单 |
| 开始播放 | await CommitPlayingAsync(localAnchorMs,songMs,rate) | 提供准确播放锚点；可为未来的计划 DSP 起点 |
| 暂停 | await CommitPausedAsync() | 先冻结音乐，再提交暂停，避免输入继续计分 |
| 继续准备 | await PrepareResumeAsync() | 清空 C 的窗口，安排新的音乐锚点 |
| 继续播放 | await CommitPlayingAsync(newAnchorMs,currentSongMs,rate) | 调用已有音频系统继续；阶段 epoch 已在准备时增加 |
| 准备失败 | await CancelPreparationAsync() | 取消已有音乐计划，更新 A 的显示 |
| 歌曲结束 | await FinishAsync() | 结算、显示分数和排行榜 |
| 返回房间 | await ReturnToLobbyAsync() | 显示房间界面，下一局重新准备 |

必须 await 准备阶段，检查所有设备状态确认后再承诺开局。状态同步失败通过异常和 CommunicationFailure 报告；A 可移出故障玩家再提交快照，或取消准备。START 等请求的去重只防止同一目标被反复触发，不接管 A 的 GameManager。

`MotionBeatConnection.ScheduledDspToLocalMs(scheduledDspSeconds,observedDspSeconds,localObservationMs)` 只做时钟算术。A 需要在同一次观察中提供自己的 DSP 时间和 `MotionBeatClient.NowMs`，不能用 BLE 开始包收到的时间代替音乐起点。

## 给 C 的输入与反馈

- 订阅 `ImuReceived(RoomPlayer,BridgeData,songMs)`，得到 acc_mg、gyro_dps 和已换算的音乐位置。C 自己实现预处理与识别。
- 板端动作模式可订阅 ActionReceived；原始模式和动作模式互斥。虚拟手表首版只生成原始数据。
- 订阅 InputReset(deviceId,reason)，切局/暂停/重连/数据间断时清空 C 的轨迹窗口；deviceId=null 表示全体。
- C/A 决定单次判定后调用 `SendFeedbackAsync(playerId,feedbackId,grade,points)`。D 仅路由到相应手表，不累加分数。
- 房间成员通过 `Model.Players` 和 MembersChanged 交给 A 显示，分数与历史记录继续由 A/C 管理。

## 断连与重接

CommunicationFailure 或 Client.Disconnected 到达时，A 应立即暂停已有音乐；RoomModel 已关闭输入门。调用同一个 Connection 的 ConnectAsync 重接，客户端保留 controller_id，提交完整暂停快照，不自动继续游戏。设备短时恢复会保留 Player ID；超过恢复窗口则从参赛名单退出，重新加入分配新 ID。

所有 RoomModel 方法、RoomManager 方法和 Pump 均应从 Unity 主线程调用。DTO 在发送时作为独立快照，不应被其他线程同时修改。

## 当前验证与依据

`python -m tools.run_integration` 编译本目录并检查实际 C# TCP 客户端与 Python 桥接。测试工程使用 System.Text.Json 实现编译用 JsonUtility 替身；实际 Unity JsonUtility 仍待 Editor 验证。官方 [FromJson](https://docs.unity3d.com/ScriptReference/JsonUtility.FromJson.html) 和 [ToJson](https://docs.unity3d.com/ScriptReference/JsonUtility.ToJson.html) 文档允许在后台线程处理普通可序列化对象；本组件通过 Pump 将业务回调送回主线程。
