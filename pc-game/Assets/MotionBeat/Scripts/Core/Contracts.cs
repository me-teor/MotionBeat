using System;
using System.Collections.Generic;
using System.Threading.Tasks;

namespace MotionBeat.Core
{
    public interface IRoomService
    {
        event Action<RoomSnapshot> Changed;
        RoomSnapshot GetSnapshot();
        bool SetReady(string playerId, bool ready);
        bool Disconnect(string playerId);
        void ClearReady();
        void SetRoundPhase(string roundId, int phaseId, GameState state);
    }

    public interface IPreparationService
    {
        bool IsReady { get; }
        bool IsMock { get; }
        string Description { get; }
    }

    public interface IGestureRecognizer
    {
        void Reset(PlayerContext context);
        IReadOnlyList<GestureEvent> Push(ImuFrame frame);
    }

    public interface IScoringPolicy
    {
        ScoreDecision Evaluate(JudgeRequest request);
        ScoreDecision CreateMiss(NoteContext note);
    }

    public interface IGameTransport : IDisposable
    {
        event Action<ImuFrame> FrameReceived;
        event Action<ControlCommand> CommandReceived;
        event Action<string> Faulted;
        Task<CommandAck> SendCommandAsync(ControlCommand command);
        Task SendFeedbackAsync(JudgmentFeedback feedback);
    }
}
