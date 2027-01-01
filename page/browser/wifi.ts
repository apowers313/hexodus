// A Wi-Fi between the browser and the simulated robot. In a gap nothing passes, either way, and nothing is lost: TCP sends
// it again, so it all comes at once afterward.
import { type AddressInfo, connect, createServer, type Socket } from 'node:net';

export async function wifi(address: string) {
  const { port } = new URL(address);
  const ends = new Set<Socket>();
  let gone = false;
  const server = createServer((browser) => {
    const robot = connect(Number(port), '127.0.0.1');
    for (const [from, to] of [[browser, robot], [robot, browser]] as const) {
      ends.add(from);
      from.setNoDelay(true);
      if (gone) from.pause();
      from.on('data', (data) => to.write(data));
      from.on('error', () => to.destroy());
      from.on('close', () => {
        ends.delete(from);
        to.destroy();
      });
    } // prettier-ignore
  });
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done));
  return {
    address: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    async gap(milliseconds: number) {
      gone = true;
      for (const end of ends) end.pause();
      await new Promise((done) => setTimeout(done, milliseconds));
      gone = false;
      for (const end of ends) end.resume();
    },
    close: () => {
      server.close();
      for (const end of ends) end.destroy();
    },
  };
}
