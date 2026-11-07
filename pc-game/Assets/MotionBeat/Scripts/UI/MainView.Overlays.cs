using MotionBeat.Core;
using UnityEngine;

namespace MotionBeat.Runtime.UI
{
    public sealed partial class MainView
    {
        private void BuildPause()
        {
            pausePanel = Box("PausePanel", stage, 0, 0, 1600, 900, new Color(0, 0, 0, .83f)).gameObject;
            var card = Box("PauseCard", pausePanel.transform, 497, 204, 606, 492, UiFactory.Surface);
            Box("PauseRail", card, 0, 0, 606, 4, UiFactory.Accent);
            L("PauseEyebrow", card, "TAKE A BREATH", 40, 27, 526, 33, 14, UiFactory.Violet, true);
            L("PauseTitle", card, "PAUSED", 40, 83, 526, 93, 72, UiFactory.Ink, true);
            L("PauseHelp", card, "音乐与判定已暂停。\n长音继续后 0.3 秒内恢复持续输入。", 40, 194, 526, 65, 20, UiFactory.Muted);
            B("ResumeButton", card, "继续演出 →", 40, 273, 526, 67, () => app.Send(CommandType.Resume), true);
            B("PauseEndRoundButton", card, "结束本局", 40, 358, 526, 51, () => app.Send(CommandType.EndRound));
            L("PauseShortcut", card, "由 PC 主控继续演出", 40, 432, 526, 26, 14, UiFactory.Muted);
        }
        private void BuildTools()
        {
            toolsPanel = Box("ToolsPanel", stage, 0, 0, 1600, 900, new Color(0, 0, 0, .9f)).gameObject;
            var card = Box("ToolsCard", toolsPanel.transform, 350, 140, 900, 620, UiFactory.Surface);
            L("ToolsHeading", card, "开发与联调", 28, 19, 650, 45, 30);
            B("CloseToolsButton", card, "关闭", 734, 24, 138, 37, () => ToggleTools());
            L("ToolsScope", card, "模拟房间 / 未接 BLE / 临时评分 proposal-v2-hold", 28, 77, 844, 34, 17, UiFactory.Violet);
            toolStatus = L("ToolsState", card, "", 28, 121, 844, 55, 16);
            B("ReplayCommandButton", card, "重发上一条命令", 28, 198, 254, 43, () => app.ReplayLast());
            B("InjectFaultButton", card, "注入全局故障", 310, 198, 254, 43, () => app.Send(CommandType.ServiceFault, CommandSource.System, reason: "人工注入全局故障"));
            B("JoinDuringRoundButton", card, "模拟中途加入", 592, 198, 280, 43, () => app.AddPlayer());
            B("PlayerStartButton", card, "当前玩家请求开始", 28, 261, 254, 43, () => app.Send(CommandType.Start, CommandSource.Player, "P" + inputPlayer));
            B("PlayerPauseButton", card, "当前玩家请求暂停", 310, 261, 254, 43, () => app.Send(CommandType.Pause, CommandSource.Player, "P" + inputPlayer));
            B("DropInputPlayerButton", card, "当前玩家模拟断连", 592, 261, 280, 43, () => app.DisconnectPlayer("P" + inputPlayer));
            B("EndRoundButton", card, "PC 提前结束本局", 28, 324, 254, 43, () => app.Send(CommandType.EndRound));
            B("PlayerLeaveButton", card, "当前玩家退出", 310, 324, 254, 43, () => app.Send(CommandType.Leave, CommandSource.Player, "P" + inputPlayer));
            B("DisconnectServiceButton", card, "断开模拟房间", 592, 324, 280, 43, () => app.Send(CommandType.Shutdown));
            practiceToggleButton = B("TogglePracticeControlsButton", card, "显示模拟动作按钮", 28, 373, 254, 35,
                () => { practiceControls.SetActive(!practiceControls.activeSelf); RefreshTools(); });
            L("PracticeScope", card, "键盘输入保留用于开发验证；真实手环尚未接入", 310, 373, 562, 35, 15, UiFactory.Muted);
            diagnostics = L("EventLog", card, "", 28, 421, 844, 170, 14, UiFactory.Muted);
            toolsPanel.SetActive(false);
        }
    }
}
