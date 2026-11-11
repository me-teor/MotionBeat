using System;
using System.Collections.Generic;
using MotionBeat.Core;
using MotionBeat.Game;
using MotionBeat.Simulation;
namespace MotionBeat.Tests
{
    public static class LongNoteCases
    {
        private static void Eq<T>(T expected,T actual) { if(!EqualityComparer<T>.Default.Equals(expected,actual))throw new Exception("Expected "+expected+" got "+actual); }
        private static void Yes(bool value) { if(!value)throw new Exception("Assertion failed"); }
        private static RhythmSession Session(ActionCode action=ActionCode.CIRCLE_CW) => new RhythmSession(
            new ChartDefinition("s","long","Long","Easy",3500,new[]{new ChartNote("hold",1000,action,1000),new ChartNote("tap",2500,ActionCode.UP)}),
            "r",1,new[]{new RoundParticipant("P1","One"),new RoundParticipant("P2","Two")},new ProposalScoringPolicy(),new ScoreConfig("proposal-v2-hold"));
        private static GestureEvent Event(double at=1000,string player="P1",ActionCode action=ActionCode.CIRCLE_CW,string id="g") =>
            new GestureEvent{gestureId=id,playerId=player,roundId="r",phaseId=1,eventSongTimeMs=at,action=action,confidence=1};
        private static PlayerContext Context(string player="P1",int phase=1) => new PlayerContext(player,"r",phase);
        private static PlayerScoreSnapshot Score(RhythmSession s,string id="P1") { foreach(var p in s.Scores())if(p.PlayerId==id)return p;throw new Exception("Missing player"); }
        private static ChartSample Sample() => new ChartSample{schemaVersion=1,songId="s",chartId="long",title="Long",notes=new[]{
            new NoteSample{noteId="hold",timeMs=1000,action="CIRCLE_CW",durationMs=1000},new NoteSample{noteId="tap",timeMs=2500,action="UP"}}};
        private static FlowCase Chart(string name,Action<ChartSample> change,bool valid) => new FlowCase(name,()=>{
            var x=Sample();change(x);Eq(valid,ChartValidator.TryCreate(x,3500,new HashSet<ActionCode>{ActionCode.UP,ActionCode.CIRCLE_CW,ActionCode.CIRCLE_CCW},out var c,out var e));
            if(valid)Yes(c.Notes[0].EndMs==x.notes[0].timeMs+x.offsetMs+x.notes[0].durationMs);else Yes(!string.IsNullOrEmpty(e));});
        public static IEnumerable<FlowCase> All()
        {
            yield return Chart("ChartAcceptsClockwiseHold",x=>{},true);
            yield return Chart("ChartAcceptsCounterclockwiseHold",x=>x.notes[0].action="CIRCLE_CCW",true);
            yield return Chart("ChartRejectsRotationWithoutDuration",x=>x.notes[0].durationMs=0,false);
            yield return Chart("ChartRejectsTooShortHold",x=>x.notes[0].durationMs=199,false);
            yield return Chart("ChartRejectsTooLongHold",x=>x.notes[0].durationMs=8001,false);
            yield return Chart("ChartRejectsNegativeDuration",x=>x.notes[0].durationMs=-100,false);
            yield return Chart("ChartRejectsArrowWithDuration",x=>x.notes[0].action="UP",false);
            yield return Chart("ChartRejectsHoldPastAudioTail",x=>x.notes[0].durationMs=3000,false);
            yield return Chart("ChartRejectsTapInsideHold",x=>x.notes[1].timeMs=1500,false);
            yield return Chart("ChartAcceptsTargetAtHoldEnd",x=>x.notes[1].timeMs=2000,true);
            yield return Chart("ChartAppliesOffsetToHoldBothEnds",x=>x.offsetMs=-500,true);
            yield return new FlowCase("HoldHeadDoesNotAwardScore",()=>{var s=Session();Eq(GestureDisposition.Holding,s.Submit(Event(),1000));Eq(0,Score(s).Score);Eq(0,Score(s).Combo);Eq(NotePlayState.Holding,s.NoteState("P1",0));});
            yield return new FlowCase("HoldScoresOnceAtExactTail",()=>{var s=Session();s.Submit(Event(),1000);s.Advance(1999);Eq(0,Score(s).Score);s.Advance(2000);Eq(1000,Score(s).Score);Eq(1,Score(s).Combo);Eq(NotePlayState.Hit,s.NoteState("P1",0));s.Advance(2300);Eq(1000,Score(s).Score);});
            yield return new FlowCase("CounterclockwiseHoldCanComplete",()=>{var s=Session(ActionCode.CIRCLE_CCW);Eq(GestureDisposition.Holding,s.Submit(Event(action:ActionCode.CIRCLE_CCW),1000));s.Advance(2000);Eq(1000,Score(s).Score);});
            yield return new FlowCase("LongTailUsesHeadTimingGrade",()=>{var s=Session();s.Submit(Event(at:1150),1150);s.SetHoldState(Context(),ActionCode.CIRCLE_CW,true,2000);Eq(Grade.Great,Score(s).LastJudgment.Grade);Eq(700,Score(s).Score);});
            yield return new FlowCase("EarlyReleaseIsSingleMiss",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.HoldBroken,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,1999));Eq(1,Score(s).Miss);Eq(0,Score(s).Score);s.Advance(2200);Eq(1,Score(s).Miss);Eq(NotePlayState.Miss,s.NoteState("P1",0));});
            yield return new FlowCase("ReleaseAtTailSucceeds",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.Hit,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,2000));Eq(1000,Score(s).Score);});
            yield return new FlowCase("BrokenHoldCannotBeRetried",()=>{var s=Session();s.Submit(Event(),1000);s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,1100);Eq(GestureDisposition.NoMatch,s.Submit(Event(1100,id:"retry"),1100));s.Advance(2000);Eq(0,Score(s).Score);Eq(1,Score(s).Miss);});
            yield return new FlowCase("UnstartedHoldMissesAtHeadDeadline",()=>{var s=Session();s.Advance(1470);Eq(0,Score(s).Miss);s.Advance(1470.01);Eq(1,Score(s).Miss);s.Advance(2001);Eq(1,Score(s).Miss);});
            yield return new FlowCase("HoldingBypassesHeadExpiry",()=>{var s=Session();s.Submit(Event(),1000);s.Advance(1400);Eq(0,Score(s).Miss);Eq(NotePlayState.Holding,s.NoteState("P1",0));});
            yield return new FlowCase("WrongRotationCannotStartHold",()=>{var s=Session();Eq(GestureDisposition.NoMatch,s.Submit(Event(action:ActionCode.CIRCLE_CCW),1000));Eq(NotePlayState.Pending,s.NoteState("P1",0));});
            yield return new FlowCase("WrongHoldStateCannotReleaseOtherDirection",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.NoMatch,s.SetHoldState(Context(),ActionCode.CIRCLE_CCW,false,1500));s.Advance(2000);Eq(1000,Score(s).Score);});
            yield return new FlowCase("RepeatedHeadDoesNotCompleteEarly",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.Duplicate,s.Submit(Event(),1000));Eq(GestureDisposition.NoMatch,s.Submit(Event(id:"g2"),1000));Eq(0,Score(s).Score);s.Advance(2000);Eq(1,Score(s).Perfect);});
            yield return new FlowCase("PlayerHoldBreakDoesNotAffectOthers",()=>{var s=Session();s.Submit(Event(),1000);s.Submit(Event(player:"P2"),1000);s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,1500);s.Advance(2000);Eq(0,Score(s).Score);Eq(1000,Score(s,"P2").Score);Eq(NotePlayState.Miss,s.NoteState("P1",0));Eq(NotePlayState.Hit,s.NoteState("P2",0));});
            yield return new FlowCase("PlayerLanesHaveIndependentPendingState",()=>{var s=Session();s.Submit(Event(),1000);Eq(NotePlayState.Holding,s.NoteState("P1",0));Eq(NotePlayState.Pending,s.NoteState("P2",0));Eq("P1",s.PlayerIds[0]);Eq("P2",s.PlayerIds[1]);});
            yield return new FlowCase("PauseFreezesActiveHold",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Advance(9000);Eq(0,Score(s).Score);Eq(0,Score(s).Miss);Eq(GestureDisposition.Paused,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,1300));Eq(NotePlayState.Holding,s.NoteState("P1",0));});
            yield return new FlowCase("ResumeReacquiresWithoutJudgingHeadAgain",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Resume(2,1300);Eq(GestureDisposition.Holding,s.SetHoldState(Context(phase:2),ActionCode.CIRCLE_CW,false,1450));Eq(GestureDisposition.Holding,s.SetHoldState(Context(phase:2),ActionCode.CIRCLE_CW,true,1500));s.Advance(2000);Eq(1000,Score(s).Score);Eq(1,Score(s).Perfect);});
            yield return new FlowCase("ResumeGraceIsInclusive",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Resume(2,1300);s.Advance(1600);Eq(0,Score(s).Miss);s.SetHoldState(Context(phase:2),ActionCode.CIRCLE_CW,true,1600);s.Advance(2000);Eq(1000,Score(s).Score);});
            yield return new FlowCase("ResumeWithoutReholdFailsOnce",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Resume(2,1300);s.Advance(1601);Eq(1,Score(s).Miss);s.Advance(2000);Eq(0,Score(s).Score);Eq(1,Score(s).Miss);});
            yield return new FlowCase("ReholdAfterGraceCannotRecover",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Resume(2,1300);Eq(GestureDisposition.HoldBroken,s.SetHoldState(Context(phase:2),ActionCode.CIRCLE_CW,true,1601));Eq(0,Score(s).Score);});
            yield return new FlowCase("OldPhaseCannotReleaseResumedHold",()=>{var s=Session();s.Submit(Event(),1000);s.Pause(1300);s.Resume(2,1300);Eq(GestureDisposition.StaleContext,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,1400));s.SetHoldState(Context(phase:2),ActionCode.CIRCLE_CW,true,1400);s.Advance(2000);Eq(1000,Score(s).Score);});
            yield return new FlowCase("DnfCancelsHoldWithoutExtraJudgment",()=>{var s=Session();s.Submit(Event(),1000);var p=new RoundParticipant("P1","One");p.MarkInactive();s.ApplyParticipants(new[]{p});s.Advance(2000);Eq(0,Score(s).Score);Eq(0,Score(s).Miss);Eq(NotePlayState.Inactive,s.NoteState("P1",0));});
            yield return new FlowCase("FinishCancelsHoldAndFreezesScore",()=>{var s=Session();s.Submit(Event(),1000);s.Finish(RoundOutcome.Aborted);s.Advance(3000);Eq(0,Score(s).Score);Eq(GestureDisposition.Paused,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,true,3000));});
            yield return new FlowCase("NextTapWorksAfterHoldCompletes",()=>{var s=Session();s.Submit(Event(),1000);s.Advance(2000);Eq(GestureDisposition.Hit,s.Submit(Event(at:2500,action:ActionCode.UP,id:"tap"),2500));Eq(2,Score(s).Combo);Eq(2000,Score(s).Score);});
            yield return new FlowCase("NextTapAtExactTailSettlesHoldFirst",()=>{var chart=new ChartDefinition("s","x","x","Easy",3000,new[]{new ChartNote("h",1000,ActionCode.CIRCLE_CW,1000),new ChartNote("tap",2000,ActionCode.UP)});var s=new RhythmSession(chart,"r",1,new[]{new RoundParticipant("P1","One")},new ProposalScoringPolicy(),new ScoreConfig("test"));s.Submit(Event(),1000);Eq(GestureDisposition.Hit,s.Submit(Event(at:2000,action:ActionCode.UP,id:"tap"),2000));Eq(2000,Score(s).Score);Eq(2,Score(s).Combo);});
            yield return new FlowCase("HoldEndExtendsNaturalRoundTail",()=>{var chart=new ChartDefinition("s","x","x","Easy",2000,new[]{new ChartNote("h",1000,ActionCode.CIRCLE_CW,1000)});var s=new RhythmSession(chart,"r",1,new[]{new RoundParticipant("P1","One")},new ProposalScoringPolicy(),new ScoreConfig("test"));Eq(2475.0,s.EndTimeMs);});
            yield return new FlowCase("NonfiniteHoldStateIgnored",()=>{var s=Session();s.Submit(Event(),1000);Eq(GestureDisposition.Invalid,s.SetHoldState(Context(),ActionCode.CIRCLE_CW,false,double.NaN));s.Advance(2000);Eq(1000,Score(s).Score);});
        }
    }
}
