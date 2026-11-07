using System;
using System.Collections.Generic;

namespace MotionBeat.Game
{
    /// <summary>Pure DSP timeline; pausing one AudioSource does not pause the DSP clock.</summary>
    public sealed class SongClock
    {
        private readonly List<PauseSpan> pauses = new List<PauseSpan>();
        private double start, pausedAt, pauseTotal, stoppedMs;
        public bool Started { get; private set; }
        public bool Paused { get; private set; }
        public bool Stopped { get; private set; }
        private struct PauseSpan { public double Start, End; }

        public void Start(double scheduledDsp)
        {
            if (!ChartValidator.Finite(scheduledDsp)) throw new ArgumentException(nameof(scheduledDsp));
            start = scheduledDsp; pauseTotal = 0; pauses.Clear(); Started = true; Paused = false; Stopped = false;
        }
        public double NowMs(double dsp)
        {
            if (!Started) return 0;
            if (Stopped) return stoppedMs;
            return 1000 * ((Paused ? pausedAt : dsp) - start - pauseTotal);
        }
        public void Pause(double dsp)
        {
            if (!Started || Paused || Stopped) return;
            pausedAt = dsp; Paused = true;
        }
        public void Resume(double dsp)
        {
            if (!Started || !Paused || Stopped) return;
            if (dsp < pausedAt) throw new ArgumentException("DSP clock moved backwards; reinitialize playback.");
            pauses.Add(new PauseSpan { Start = pausedAt, End = dsp });
            pauseTotal += dsp - pausedAt; Paused = false;
        }
        public void Stop(double dsp) { if (Started && !Stopped) { stoppedMs = NowMs(dsp); Stopped = true; } }
        public void Reset() { Started = false; Paused = false; Stopped = false; pauses.Clear(); pauseTotal = 0; }
        public bool TryMapHistorical(double eventDsp, out double songMs)
        {
            songMs = 0;
            if (!Started || !ChartValidator.Finite(eventDsp) || eventDsp < start) return false;
            double removed = 0;
            foreach (var pause in pauses)
            {
                if (eventDsp >= pause.Start && eventDsp < pause.End) return false;
                if (eventDsp >= pause.End) removed += pause.End - pause.Start;
            }
            if (Paused && eventDsp >= pausedAt) return false;
            songMs = 1000 * (eventDsp - start - removed);
            return songMs >= 0;
        }
    }
}
