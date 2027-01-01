# 10. The page is locked until somebody at the robot chooses a password; HTTPS with an own certificate and one password

Status: accepted, 2026-12-29. Changed on 2026-12-31: the first setup is done in a browser. Before that the page was off until a file on the card switched it on. A program on the robot needs no key since [record 29](0029-one-library-in-the-middle.md).

## Situation

A robot should be set up like other devices at home, without editing a text file. But nobody on the network may take a fresh robot over. Passwords must not be readable. Everything must work without internet. The robot has one owner, with several computers and some programs, and the owner wants no command line tool.

## Decision

A fresh robot serves one locked screen: it takes the first password, together with a code that only the robot's display shows. Nothing else answers before that. With no network it opens a Wi-Fi of its own, whose password is on the display; there the page is plain HTTP, and takes the robot's password and the home Wi-Fi in one step. Both ways end after an hour, and forever once there is a password. The web program has no rights for this; a host service with one narrow door does it.

A setup file on the card does the same without a browser, and is the way back after a forgotten password. A host service applies it at every start, whole or not at all, and erases the passwords. The page is served on one HTTPS port with a certificate the robot makes. The browser warns until the owner installs that certificate or accepts it after comparing the fingerprint. The page supports current Chrome, Edge, Firefox and Safari on a computer.

One password; no user names, no roles. Each browser gets a sign-in cookie that ends 90 days after its last use. Changing the password signs out all other browsers. Forgotten: a new one in the setup file and a restart, which signs out every browser. Programs use one program key, made on the page, which cannot clear a stop, turn off the motors or change access; a new key closes the connections of the old one.

## Rejected

| Alternative | Why not |
|---|---|
| Plain HTTP in the home network | Password and commands readable by everyone in the network; the browser also withholds some functions |
| Plain HTTP with a password scheme in the page | The page itself could be altered on the way |
| A public name and certificate | Needs internet and a domain |
| Private network program (VPN) | Good, and possible beside this; but a further program and often an account elsewhere |
| First visitor sets the password on the page, without a code | Anybody on the network could be first |
| The page off until a file switches it on | Nobody expects to edit a file for a device at home. It was so until 2026-12-31 |
| A reset at the robot | Whoever walks past could take it over |
| HTTPS on the robot's own Wi-Fi | A warning that says "not private", without internet to look it up. That Wi-Fi is encrypted, and joining it took the code |
| A command line tool for setup | A program of its own for what a file and the page do |
| A page for phones and tablets | Not wanted by the owner; it would need layouts, touch rules and certificate steps of its own |
| A separate web proxy | uvicorn does HTTPS itself |
| User accounts and roles | One owner |
| No password on the home network | Other people's devices are on it |
| One key per program | More to manage, for one owner's own programs |

## Consequences

A few minutes of work per computer, again after at most 825 days, the limit of Apple's systems. Whoever holds the card holds the robot. A mistake in the setup file is found only by looking at the display or the card. Somebody who reads the display in the first hour can choose the password first; the owner then finds it taken. A guest cannot be given a view without control. A single lost computer is shut out by changing the password, which signs out the others too.

## Look at it again when

Trial 9 fails, or somebody else must have access without the owner's rights.
