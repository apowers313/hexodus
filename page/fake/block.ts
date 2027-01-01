// A wooden block that the fake robot can take: it lies on the floor, or hangs between the jaws. No physics: nothing can push
// it or knock it over, and what is let go of stands on the floor at once.
import { inward, mul, outward, type Place, rolled, type Turn, type Vec } from '../src/robot/shape.ts';

export const SIDE = 0.04;
const WIDEST = 0.027; // from the middle to each jaw when they are open, by the robot's drawing
/** The angle at which the jaws of the ROSpider are so far from their middle, by its drawing: each swings on a bar of 30 mm. */
const angleOf = (apart: number) => Math.asin((apart + 0.0013) / 0.03) - 0.54;
const back = (t: Turn): Turn => [0, 1, 2].map((k) => t.map((row) => row[k as 0 | 1 | 2])) as Turn;

export class Block {
  /** in the axes of the room, as everything here */
  place: Place;
  private held: Place | undefined; // in the axes of the jaws
  /** `turn`: radians, counterclockwise from above */
  constructor(x: number, y: number, turn = 0) {
    this.place = { at: [x, y, SIDE / 2], turn: rolled([0, 0, turn]) };
  }
  /**
   * The hand is here now, with its jaws at this angle. `tip`: the point between them, z along the hand, y from jaw to jaw.
   * Gives the angle beyond which they cannot close, while the block is between them.
   */
  follow(tip: Place, jaws: number): number | undefined {
    const own = mul(back(tip.turn), this.held ? mul(tip.turn, this.held.turn) : this.place.turn);
    const half = (SIDE / 2) * own[1].reduce((sum, v) => sum + Math.abs(v), 0); // across the jaws
    const stop = angleOf(half);
    if (this.held) {
      if (jaws < stop + 0.03) {
        this.place = { at: outward(tip, this.held.at), turn: mul(tip.turn, this.held.turn) };
        return stop;
      }
      const [x, y] = this.place.at;
      const { turn } = this.place;
      this.place = { at: [x, y, SIDE / 2], turn: rolled([0, 0, Math.atan2(turn[1][0], turn[0][0])]) };
      this.held = undefined;
      return undefined;
    }
    const at: Vec = inward(tip, this.place.at);
    const between = Math.abs(at[1]) + half < WIDEST && Math.abs(at[0]) < 0.018 && at[2] > -0.03 && at[2] < 0.044;
    if (!between || jaws < stop - 0.1) return undefined; // jaws that were closed before do not reach around it
    if (jaws <= stop) this.held = { at: [at[0], 0, at[2]], turn: own }; // closing, they bring it to their middle
    return stop;
  }
  get taken() {
    return this.held !== undefined;
  }
}
