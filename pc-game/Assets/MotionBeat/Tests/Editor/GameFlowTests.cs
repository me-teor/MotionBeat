using System;
using System.Collections.Generic;
using NUnit.Framework;

namespace MotionBeat.Tests
{
    public sealed class GameFlowTests
    {
        public static IEnumerable<TestCaseData> Cases()
        {
            foreach (var test in LongNoteCases.All()) yield return new TestCaseData(test.Run).SetName(test.Name);
            foreach (var test in RhythmCases.All()) yield return new TestCaseData(test.Run).SetName(test.Name);
            foreach (var test in FlowCases.All()) yield return new TestCaseData(test.Run).SetName(test.Name);
        }
        [TestCaseSource(nameof(Cases))]
        public void StateMachineContract(Action test) { test(); }
    }
}
