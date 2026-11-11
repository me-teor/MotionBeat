# MotionBeat BLE 通信协议

状态：已实现并在真机验证（v1）

本页不再是规范正文。协议正文已于实现阶段迁至：

- **权威版本**：[`pc-bridge/docs/protocol_v1.md`](../../pc-bridge/docs/protocol_v1.md)（帧格式、字段偏移、枚举、ACK、时间语义）
- **BLE 发送规则**：[`pc-bridge/docs/B4_ble_transport_v1.md`](../../pc-bridge/docs/B4_ble_transport_v1.md)（20 字节单帧、MTU 23、聚合关闭）
- **控制 API**：[`pc-bridge/docs/controller_api.md`](../../pc-bridge/docs/controller_api.md)

## 实现分布

| 位置 | 内容 |
|---|---|
| `firmware/sf32lb52/src/mb_proto.c` | 板端编解码、去重缓存、ACK 生成 |
| `firmware/sf32lb52/src/mb_ble.c` | GATT Service/TX/RX/INFO 与 Notify |
| `pc-bridge/bridge/protocol.py` | PC 端编解码（与固件逐字节一致，含黄金帧互测） |
| `tools/board-test/mb_protocol.py` | 板测工具的独立实现，用于交叉校验 |

三处实现共用同一组测试向量：`pc-bridge/tests/test_protocol.py:14-34` 的 11 组载荷字节向量，
以及黄金帧 `11 00 2A 00 E8 03 00 00 64 00 38 FF E8 03 00 00 7B 00 D3 FF`。

## 已知未收口

- `shared/protocol/` 仍为空目录。上表的 D 组文档目前是唯一权威版本，
  合入公共规范前不要另建第二份。
- 固件不接受下行 ACK（`mb_proto.c` 将 `MB_T_ACK` 归为 `MB_PARSE_NOT_FOR_US`），
  与 `protocol_v1.md` 中「PC 对上行操作的 ACK」一节存在方向性差异，待 B/D 确认后统一。
