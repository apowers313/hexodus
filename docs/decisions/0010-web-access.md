# 10. The page is off until the setup file switches it on; then HTTPS with an own certificate and one password

Status: accepted, 2026-12-29.

## Situation

Nothing but SSH may be open on a fresh system. Passwords must not be readable. Everything must work without internet. The robot has one owner, with several computers and some programs, and the owner wants no command line tool.

## Decision

A setup file on the card, filled in when the card is written, gives Wi-Fi, SSH keys, page on or off, and the page's password. A host service applies it at every start, whole or not at all, and erases the passwords. The page is then served on one HTTPS port with a certificate the robot makes. The browser warns until the owner installs that certificate or accepts it after comparing the fingerprint. The page supports current Chrome, Edge, Firefox and Safari on a computer.

One password; no user names, no roles. Each browser gets a sign-in cookie that ends 90 days after its last use. Changing the password signs out all other browsers. Forgotten: a new one in the setup file and a restart, which signs out every browser. Programs use one program key, made on the page, which cannot clear a stop, turn off the motors or change access; a new key closes the connections of the old one.

## Rejected

| Alternative | Why not |
|---|---|
| Plain HTTP at home | Password and commands readable by everyone in the network; the browser also withholds some functions |
| Plain HTTP with a password scheme in the page | The page itself could be altered on the way |
| A public name and certificate | Needs internet and a domain |
| Private network program (VPN) | Good, and possible beside this; but a further program and often an account elsewhere |
| First visitor sets the password on the page | Anybody on the network could be first |
| A command line tool for setup | A program of its own for what a file and the page do |
| A page for phones and tablets | Not wanted by the owner; it would need layouts, touch rules and certificate steps of its own |
| A separate web proxy | uvicorn does HTTPS itself |
| User accounts and roles | One owner |
| No password on the home network | Other people's devices are on it |
| One key per program | More to manage, for one owner's own programs |

## Consequences

A few minutes of work per computer, again after at most 825 days, the limit of Apple's systems. Whoever holds the card holds the robot. A mistake in the file of a first start is found only by looking at the display or the card. A guest cannot be given a view without control. A single lost computer is shut out by changing the password, which signs out the others too.

## Look at it again when

Trial 9 fails, or somebody else must have access without the owner's rights.
