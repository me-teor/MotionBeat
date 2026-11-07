using MotionBeat.Game;
using UnityEngine;

namespace MotionBeat.Runtime
{
    public sealed class MusicPlayback
    {
        private readonly AudioSource source;
        private bool pausedBeforeStart;
        public SongClock Clock { get; } = new SongClock();
        public double SongMs => Clock.NowMs(AudioSettings.dspTime);
        public bool Muted { get => source.mute; set => source.mute = value; }
        public int SamplePosition => source.timeSamples;
        public MusicPlayback(AudioSource source) { this.source = source; source.loop = false; source.playOnAwake = false; }
        public void Play(AudioClip clip)
        {
            source.Stop(); source.clip = clip;
            double start = AudioSettings.dspTime + .2;
            Clock.Start(start); source.PlayScheduled(start);
        }
        public void Pause()
        {
            pausedBeforeStart = SongMs < 0;
            Clock.Pause(AudioSettings.dspTime);
            if (pausedBeforeStart) source.Stop(); else source.Pause();
        }
        public void Resume()
        {
            double remaining = -SongMs / 1000.0;
            Clock.Resume(AudioSettings.dspTime);
            if (pausedBeforeStart) source.PlayScheduled(AudioSettings.dspTime + remaining); else source.UnPause();
        }
        public void Stop() { Clock.Stop(AudioSettings.dspTime); source.Stop(); }
        public void Reset() { source.Stop(); source.clip = null; Clock.Reset(); }
    }
}
