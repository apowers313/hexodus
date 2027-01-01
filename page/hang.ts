/**
 * The one limit of every test, in milliseconds: an hour. It only ends a hang; no test is judged by it. Far above what any
 * test needs: with four browsers on two busy cores one that passed took 13 minutes.
 */
export const HANG = 3_600_000;
