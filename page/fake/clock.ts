// The time of a fake robot. It stands still until somebody turns it, so how fast the computer is changes nothing.

interface Job {
  at: number;
  every?: number;
  run: () => void;
}

export class Clock {
  /** milliseconds since it began */
  now = 0;
  private readonly begun: number;
  private readonly jobs = new Set<Job>();

  constructor(begun = Date.now()) {
    this.begun = begun;
  }
  date = () => new Date(this.begun + this.now);
  /** Does it once, or again and again until the function returned is called. */
  after = (ms: number, run: () => void) => this.add({ at: this.now + ms, run });
  every = (ms: number, run: () => void) => this.add({ at: this.now + ms, every: ms, run });
  private add(job: Job) {
    this.jobs.add(job);
    return () => void this.jobs.delete(job);
  }
  /** Everything that is due meanwhile is done, in its order and at its own time. */
  go(ms: number) {
    const end = this.now + ms;
    for (;;) {
      const next = [...this.jobs].filter((j) => j.at <= end).sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      this.now = next.at;
      if (next.every === undefined) this.jobs.delete(next);
      else next.at += next.every;
      next.run();
    }
    this.now = end;
  }
  /** It goes with the clock of this computer, for a person or a browser that nobody can turn. */
  live() {
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      this.go(Math.min(now - last, 1000)); // a computer that slept does not catch up
      last = now;
    }, 10);
    return () => clearInterval(timer);
  }
}
