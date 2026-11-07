using System;
using System.Collections.Generic;
using MotionBeat.Core;
using MotionBeat.Game;
using MotionBeat.Simulation;
namespace MotionBeat.Tests
{
    public static class RhythmCases
    {
        private static void Eq<T>(T expected,T actual) { if(!EqualityComparer<T>.Default.Equals(expected,actual))throw new Exception("Expected "+expected+" got "+actual); }
        private static void Yes(bool value) { if(!value)throw new Exception("Assertion failed"); }
        private static void Near(double expected,double actual) { if(Math.Abs(expected-actual)>.001)throw new Exception("Expected "+expected+" got "+actual); }
        private static ChartSample Sample() => new ChartSample { schemaVersion=1,songId="s",chartId="c",title="Test",notes=new[]{new NoteSample{noteId="n1",timeMs=1000,action="UP"},new NoteSample{noteId="n2",timeMs=1500,action="LEFT"}} };
        private static RhythmSession Session() => new RhythmSession(new ChartDefinition("s","c","Test","Easy",2500,new[]{new ChartNote("n1",1000,ActionCode.UP),new ChartNote("n2",1500,ActionCode.LEFT)}),"r",1,new[]{new RoundParticipant("P1","One"),new RoundParticipant("P2","Two"),new RoundParticipant("P3","Three")},new ProposalScoringPolicy(),new ScoreConfig("proposal-v1",50,100,180));
        private static GestureEvent Event(string id="g",string player="P1",double at=1000,ActionCode action=ActionCode.UP) => new GestureEvent {gestureId=id,playerId=player,roundId="r",phaseId=1,eventSongTimeMs=at,action=action,confidence=1};
        private static PlayerScoreSnapshot Score(RhythmSession s,string id="P1") { foreach(var p in s.Scores())if(p.PlayerId==id)return p;throw new Exception("Missing player"); }
        private static FlowCase ChartCase(string name,Action<ChartSample> change,bool valid) => new FlowCase(name,()=>{var x=Sample();change(x);Eq(valid,ChartValidator.TryCreate(x,2500,new HashSet<ActionCode>{ActionCode.UP,ActionCode.LEFT},out var chart,out var error));if(valid)Yes(chart!=null);else Yes(!string.IsNullOrEmpty(error));});
        public static IEnumerable<FlowCase> All()
        {
            yield return ChartCase("ChartAcceptsValidNotes",x=>{},true);
            yield return ChartCase("ChartAppliesOffset",x=>x.offsetMs=-500,true);
            yield return ChartCase("ChartRejectsNegativeOffsetTarget",x=>x.offsetMs=-1001,false);
            yield return ChartCase("ChartRejectsPastAudio",x=>x.offsetMs=1001,false);
            yield return ChartCase("ChartRejectsDuplicateId",x=>x.notes[1].noteId="n1",false);
            yield return ChartCase("ChartRejectsSameTimestamp",x=>x.notes[1].timeMs=1000,false);
            yield return ChartCase("ChartRejectsUnsorted",x=>x.notes[1].timeMs=900,false);
            yield return ChartCase("ChartRejectsUnknownAction",x=>x.notes[0].action="FLY",false);
            yield return ChartCase("ChartRejectsUnsupportedAction",x=>x.notes[0].action="CIRCLE_CW",false);
            yield return ChartCase("ChartRejectsNumericAction",x=>x.notes[0].action="0",false);
            yield return ChartCase("ChartRejectsWrongSchema",x=>x.schemaVersion=2,false);
            yield return ChartCase("ChartRejectsEmptyTargets",x=>x.notes=new NoteSample[0],false);
            yield return new FlowCase("ChartRejectsNaNAudio",()=>Yes(!ChartValidator.TryCreate(Sample(),double.NaN,null,out var c,out var e)));
            yield return new FlowCase("AudioPathCannotEscape",()=>{bool rejected=false;try{ChartValidator.ResolveAudioPath("C:/Songs/Test","../other.wav");}catch(ArgumentException){rejected=true;}Yes(rejected);});
            yield return new FlowCase("AudioPathAllowsChild",()=>Yes(ChartValidator.ResolveAudioPath("C:/Songs/Test","audio/song.wav").EndsWith("song.wav")));
            yield return new FlowCase("DspClockPrerollAndProgress",()=>{var c=new SongClock();c.Start(10);Near(-200,c.NowMs(9.8));Near(1500,c.NowMs(11.5));});
            yield return new FlowCase("DspClockLongPauseNoDrift",()=>{var c=new SongClock();c.Start(10);c.Pause(11);Near(1000,c.NowMs(21));c.Resume(21);Near(1500,c.NowMs(21.5));});
            yield return new FlowCase("HistoricalTimestampUsesEarlierPausesOnly",()=>{var c=new SongClock();c.Start(10);c.Pause(11);c.Resume(21);c.Pause(22);c.Resume(25);Yes(c.TryMapHistorical(10.5,out var a));Near(500,a);Yes(c.TryMapHistorical(21.5,out var b));Near(1500,b);Yes(c.TryMapHistorical(25.5,out var d));Near(2500,d);});
            yield return new FlowCase("HistoricalPausedEventRejected",()=>{var c=new SongClock();c.Start(10);c.Pause(11);c.Resume(21);Yes(!c.TryMapHistorical(12,out var a));Yes(!c.TryMapHistorical(9,out a));});
            yield return new FlowCase("PauseBeforeScheduledStart",()=>{var c=new SongClock();c.Start(10);c.Pause(9.9);c.Resume(20);Near(-100,c.NowMs(20));Near(100,c.NowMs(20.2));});
            yield return new FlowCase("ClockStopAndReset",()=>{var c=new SongClock();c.Start(10);c.Stop(11);Near(1000,c.NowMs(40));c.Reset();Near(0,c.NowMs(50));Yes(!c.Started);});
            foreach(int delta in new[]{-181,-180,-101,-100,-51,-50,0,50,51,100,101,180,181})
            {
                int d=delta;yield return new FlowCase("JudgmentBoundary_"+d,()=>{var s=Session();var result=s.Submit(Event(at:1000+d),1000+d);int a=Math.Abs(d);Eq(a>180?GestureDisposition.NoMatch:GestureDisposition.Hit,result);if(a<=180)Eq(a<=50?Grade.Perfect:a<=100?Grade.Great:Grade.Good,Score(s).LastJudgment.Grade);});
            }
            yield return new FlowCase("WrongActionCannotConsumeTarget",()=>{var s=Session();Eq(GestureDisposition.NoMatch,s.Submit(Event(action:ActionCode.DOWN),1000));Eq(GestureDisposition.Hit,s.Submit(Event("other"),1000));});
            yield return new FlowCase("LowConfidenceIgnored",()=>{var s=Session();var e=Event();e.confidence=.69f;Eq(GestureDisposition.LowConfidence,s.Submit(e,1000));Eq(0,Score(s).Score);});
            yield return new FlowCase("ConfidenceThresholdAccepted",()=>{var s=Session();var e=Event();e.confidence=.70f;Eq(GestureDisposition.Hit,s.Submit(e,1000));});
            yield return new FlowCase("DuplicateGestureDoesNotScoreTwice",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.Duplicate,s.Submit(Event(),1000));Eq(1000,Score(s).Score);});
            yield return new FlowCase("DifferentGestureCannotScoreResolvedNote",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.NoMatch,s.Submit(Event("g2"),1000));Eq(1,Score(s).Combo);});
            yield return new FlowCase("PlayersResolveTargetsIndependently",()=>{var s=Session();s.Submit(Event(),1000);s.Submit(Event(player:"P2"),1000);Eq(1000,Score(s,"P2").Score);Eq(0,Score(s,"P3").Score);});
            yield return new FlowCase("OldRoundIsRejected",()=>{var s=Session();var e=Event();e.roundId="old";Eq(GestureDisposition.StaleContext,s.Submit(e,1000));});
            yield return new FlowCase("OldPhaseRejectedAfterResume",()=>{var s=Session();s.Pause();s.Resume(2);Eq(GestureDisposition.StaleContext,s.Submit(Event(),1000));var e=Event("new");e.phaseId=2;Eq(GestureDisposition.Hit,s.Submit(e,1000));});
            yield return new FlowCase("PausedInputAndExpiryDoNothing",()=>{var s=Session();s.Pause();Eq(GestureDisposition.Paused,s.Submit(Event(),1000));s.Advance(5000);Eq(0,Score(s).Miss);});
            yield return new FlowCase("LateAllowanceInclusive",()=>{var s=Session();Eq(GestureDisposition.Hit,s.Submit(Event(),1120));});
            yield return new FlowCase("TooLateIgnored",()=>{var s=Session();Eq(GestureDisposition.Late,s.Submit(Event(),1121));});
            yield return new FlowCase("MissWaitsUntilGoodPlusLate",()=>{var s=Session();s.Advance(1300);Eq(0,Score(s).Miss);s.Advance(1300.01);Eq(1,Score(s).Miss);s.Advance(1301);Eq(1,Score(s).Miss);});
            yield return new FlowCase("BoundaryLateEventCanStillHit",()=>{var s=Session();s.Advance(1300);Eq(GestureDisposition.Hit,s.Submit(Event(at:1180),1300));});
            yield return new FlowCase("MissResetsComboPreservesMax",()=>{var s=Session();s.Submit(Event(),1000);s.Advance(1801);Eq(0,Score(s).Combo);Eq(1,Score(s).MaxCombo);Eq(1,Score(s).Miss);Near(50,Score(s).Accuracy);});
            yield return new FlowCase("ConsecutiveTargetsBuildCombo",()=>{var s=Session();s.Submit(Event(),1000);s.Submit(Event("g2",at:1500,action:ActionCode.LEFT),1500);Eq(2,Score(s).Combo);Near(100,Score(s).Accuracy);});
            yield return new FlowCase("DnfCannotScoreOrAccumulateMiss",()=>{var s=Session();var p=new RoundParticipant("P1","One");p.MarkInactive();s.ApplyParticipants(new[]{p});Eq(GestureDisposition.InactivePlayer,s.Submit(Event(),1000));s.Advance(2500);Eq(0,Score(s).Miss);Yes(Score(s).Dnf);});
            yield return new FlowCase("DnfCannotRejoinSameRound",()=>{var s=Session();var p=new RoundParticipant("P1","One");p.MarkInactive();s.ApplyParticipants(new[]{p});s.ApplyParticipants(new[]{new RoundParticipant("P1","One")});Yes(Score(s).Dnf);});
            yield return new FlowCase("TiedRanksAreCompetitionRanks",()=>{var s=Session();s.Submit(Event(player:"P1"),1000);s.Submit(Event(player:"P2"),1000);var r=s.Rankings();Eq(1,r[0].Rank.Value);Eq(1,r[1].Rank.Value);Eq(3,r[2].Rank.Value);Eq("P1",r[0].Player.PlayerId);});
            yield return new FlowCase("DnfPlacedLastWithoutRank",()=>{var s=Session();s.Submit(Event(),1000);var p=new RoundParticipant("P1","One");p.MarkInactive();s.ApplyParticipants(new[]{p});var r=s.Rankings();Eq("P1",r[2].Player.PlayerId);Yes(!r[2].Rank.HasValue);});
            yield return new FlowCase("AbortedRoundHasNoRanks",()=>{var s=Session();foreach(var r in s.Finish(RoundOutcome.Aborted).Rankings)Yes(!r.Rank.HasValue);});
            yield return new FlowCase("ResultFrozenAndFinishIdempotent",()=>{var s=Session();s.Submit(Event(),1000);var r=s.Finish(RoundOutcome.Completed);s.Advance(9000);s.Submit(Event("other",at:1500,action:ActionCode.LEFT),1500);Yes(ReferenceEquals(r,s.Finish(RoundOutcome.Aborted)));Eq(1000,Score(s).Score);Eq(0,Score(s).Miss);});
            yield return new FlowCase("NewRoundStartsWithCleanScore",()=>{var s=Session();s.Submit(Event(),1000);s.Finish(RoundOutcome.Completed);Eq(0,Score(Session()).Score);});
            yield return new FlowCase("NonfiniteAndFutureInputRejected",()=>{var s=Session();Eq(GestureDisposition.Invalid,s.Submit(Event(at:double.NaN),1000));Eq(GestureDisposition.Invalid,s.Submit(Event(at:1002),1000));var e=Event();e.confidence=float.NaN;Eq(GestureDisposition.Invalid,s.Submit(e,1000));});
        }
    }
}
