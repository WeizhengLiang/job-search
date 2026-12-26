# Riot Games, Technical Game Design Intern, Summer 2027

Closes 2027-01-04, 11:59 pm Pacific. Remote, 40 hours a week, 12 weeks, $44.86 an hour.
Form: https://www.riotgames.com/en/work-with-us/job/8356525?gh_jid=8356525
Resume: Technical Game Designer track. Riot asks for your own words, so treat every draft here as raw material.

## Requirements

| Riot asks for | You have | State |
| --- | --- | --- |
| Graduation in the 2026 or 2027 academic year | May 2028 | Risk. Choose "Other". Enter May 2028 as the end date |
| Computer Science, Engineering or Technology related field | M.S. Game Design and Development (transferred from M.S. Computer Science), B.A. Computer Science | Enter both schools. The form has the subjects "Game Design" and "Computer Science" |
| Data structures and algorithms | Data Structures, Algorithms (A), Software Methodology, Computer Architecture | Met |
| C++ and Blueprints in Unreal | Fly Me 2 the Stars, February to May 2026, C++ and Blueprints | Met. Reread the code before an interview |
| Deep League or TFT experience | League since about 2013, Platinum. TFT since release, Silver | Met |
| GPA of 3.0 | 3.94 on the transcript (78.80 points, 20 units) | Met |

## Product: League of Legends

Your League history is longer and your rank is higher. The posting also names "ARAM: Mayhem" as a project for this role.
That is the augment mode on the Howling Abyss, and it is what you play most. TFT is optional: Riot lets you answer for both.

## The design question (required, no length limit)

> League: Describe two problems with current LoL: one large, and one small, and give a recommendation for addressing each problem.

### Large problem: the world does not reach the match

From the owner: the problem, the two-direction method, the "so what?" test, and the choice of the living front.
From Claude: the front rules, bond augments (the owner likes them), the limits and the tests. Change anything you do not believe.

> League has a rich world, but my matches do not use it. I know Runeterra from cinematics, champion designs and ability kits.
> Inside a match, that knowledge almost never changes a decision I make. New modes are fun, and ARAM: Mayhem is the one I play most.
> But a new mode mostly gives me new rules for the same fight, and soon I see the same pattern.
>
> League has tried to give players a side. I remember God-King Garen against God-King Darius, and Nightbringer Yasuo against
> Dawnbringer Riven. Players were split in two, one side won, and the winners got rewards. But the fight on the map stayed the same. So
> what? In World of Warcraft, my side means something because I meet the other side in the world.
>
> I design from two directions. From the world, I ask what Runeterra allows. From the game, I ask what the champions already do.
> My recommendation passes both: a living front in ARAM: Mayhem.
>
> 1. Two regions fight over the bridge, for example Demacia and Noxus. You pledge to one of them for the season.
> 2. Champions with a tie to that war can be offered a bond augment. Garen for Demacia gets one bond. Garen fighting for Noxus gets
>    another, because he now faces his own home.
> 3. Match results move the front. When the bridge changes hands, the map and the bonds on offer change for everyone in the next match.
>
> I think a side would also help with toxic behavior. When I play only for my champion, a teammate's mistake feels personal. When we are
> pledged to the same side, we share a reason that is not about me, so a strange choice is easier to accept. The conflict belongs to the
> game, and it can stay there when the match ends.
>
> The rule for every part is "so what?". If the front moves and I would still play the same way, that part is not finished.
>
> The biggest risks are fairness and sameness. Holding the bridge changes the options, never the power, and both teams get offers of equal
> strength. A bond changes one ability and competes with normal augments, because Traits showed that a shared system can outshine the
> champion. If one region has too few players, others can join a match as mercenaries. A side can also create new blame,
> so the front counts team results and never shows who lost it. I would start small: two regions, two weeks and
> a few bonds in a data table that designers can edit. Then I would check whether players pick bonds at equal power, whether they can say who
> holds the bridge, whether they come back after the first week, and whether chat reports go down.

Decided by the owner on 2026-12-25: a season pledge. An interviewer may ask why the game does not give each team a side instead.
Short answer: that is easier to match, but nobody belongs to anything, so "so what?" returns. The cost is uneven sides, longer queues, and
friends with different pledges.

An interviewer may also say that factions make players more hostile. Agree that they can. The claim is only that a shared reason
makes choices inside your own team less personal, and that chat reports would show if it is true. Do not write that toxicity will end.
Game studies calls this border between play and real life the "magic circle". Use the term only if you know it from class.

Rejected by the owner: place augments (still less connected, same pattern) and champion memories (fragile, not mainstream for League).

### Small problem: there is no easy way to ask for advice or to say no

This is the owner's own habit and idea. Claude added the button, the limit and the test.

> In ARAM: Mayhem I can see my teammates' augment choices, and I often ask them which one I should take. When I take their suggestion,
> that is teamwork. When I say no and give a reason, that is teamwork too. The trouble is silence, or advice that nobody asked for.
> People hate to be taught how to play. They accept a strange choice more easily when you tell them why, even if the reason is "it's fun".
>
> I would add an Ask button to the augment screen. Teammates tap the card they like. I take it, or I answer with one tap: "it fits my
> build", "I have a plan", "for Demacia" or "it's fun". Advice then comes only when a player invites it. The risk is more noise in a fast mode, so I would
> allow one question for each choice. I would test how often teammates answer, and whether those matches have fewer chat reports.

Check in the game first: does a ping on an augment already tell your teammates something? A web search found no such feature.
A real match would make this stronger: [who you asked, what they said, what you picked].

### What Riot already said, so the answer does not sound unaware

- 2021: story behind a grind made gameplay an "undesirable obstacle" for lore fans. In-client visual novels have "scope limitations".
  https://www.leagueoflegends.com/en-us/news/dev/looking-back-on-sentinels-of-light/
- 2019: players tried new modes but returned to Summoner's Rift "after the novelty wore off".
  https://www.leagueoflegends.com/en-us/news/dev/dev-state-of-modes/
- 2024: Riot wanted Seasons to "immerse you" in Runeterra, in the client and in the match.
  https://www.leagueoflegends.com/en-us/news/dev/dev-seasons-in-2025/
- 2017 and 2018 VS events: players chose a side and did missions. In 2018 Darius won, 13.57 to 13.35. His side got a bonus of 1,000 Blue
  Essence. These are fan and news reports, and they describe no change to the fight itself. Correct the draft if you remember one.
  https://www.riftherald.com/lol-gameplay/2018/7/12/17565400/versus-2018-darius-wins
  https://www.surrenderat20.net/2017/06/vs-event-dawnbringer-riven-and.html
- The Hunt is On! is a Nemesis Quest between Rengar and Kha'Zix. It is a good interview example of a bond that already exists.
  https://wiki.leagueoflegends.com/en-us/Rengar
- May 2026: Mayhem is a "champion-first" mode. Riot removed Traits because games felt too similar and Traits outshone champions.
  https://www.leagueoflegends.com/en-us/news/dev/dev-augmentmaxxing-aram-mayhem/

### Leave out

- Summoner's Rift balance. The owner has not played ranked for a long time.
- "No mode has a story." Swarm had a Story mode in 2024.
- "Most players feel this." Write "I feel this".

## Why are you interested in working at Riot Games? (limit: 255 characters)

> I have played League since about 2013, and ARAM: Mayhem is what I play most now. I admire its world, but I rarely feel it inside a match. I want to work with the people who can close that gap, on the mechanics and the tools behind them.

This draft has 236 characters.

## Why do you want to pursue Technical Game Design?

From the owner: acting, the practical choice of computer science, games as the crossroads, and the pivot at USC.
From Claude: the sentence that links acting to players, and the order. Change anything that you do not believe.

> As an undergraduate, I first wanted to be an actor, in theater and in film. For practical reasons, I chose computer science. I
> never lost the passion for creative work, and games are where the two meet: technology and performance.
>
> I came to USC for the M.S. in Computer Science. Three of my first five classes were about game design, production and story, and they
> brought that passion back. So I moved to the M.S. in Game Design and Development. I did not leave engineering. I chose where to use it.
>
> Technical game design is where I use both. An actor works for the audience's reaction, and I build for the player's. For a webcam
> dance game, where the player is the performer, I built a Unity sequencer that let choreographers edit timing in a spreadsheet and test
> any of 402 steps against the music. They could try an idea without waiting for me.
>
> In Fly Me 2 the Stars, a two-person Unreal game, I made the story wait for the player. The dialogue moves on when they enter orbit or
> photograph a hidden object. I first asked for the photos in a fixed order, then rebuilt it so that players can find them in any order.
>
> I want to do both jobs, the tool and the mechanic, on a game with a live audience.

The turn-based RPG example (enemies commit to a target, redesigned warnings) is a good spare for an interview.

## Resume lines for the Unreal project

> Fly Me 2 the Stars · Technical Designer, team of 2 · February to May 2026 · Unreal Engine 5, C++, Blueprints
> - Built the photography system in C++: capture, zoom, focus, exposure, gallery, and hidden objects that appear at the right exposure.
> - Built dialogue and game flow that wait for over 20 kinds of gameplay events, with lines edited in Google Sheets and imported by Python.

The Git history supports this split. The owner wrote photography, dialogue, game flow, discovery, asteroid belt and music.
The teammate wrote most of the ship, planets and orbits, so do not claim those.
The repo is private and shared. Ask the teammate before you show code or publish it. A short video is enough for the form.
The repo also contains AI agent plans. Be ready to explain `DialogManager`, `GameFlowManager` and `PhotographyManager` without help.

## Form answers

| Field | Answer |
| --- | --- |
| Email, phone | On the resume |
| Resume | `applications/riot/Weizheng_Liang_Resume.pdf` |
| Transcript | `applications/riot/unofficial-transcript.pdf` |
| Additional documents | `applications/riot/usc-admission-letter.pdf` |
| Graduation year | Other (May 2028) |
| Education | USC, Master's, "Game Design". Rutgers University, Bachelor's, "Computer Science" |
| Product | League of Legends |
| Three written answers | `applications/riot/answers-v3.txt` (version 2 plus the owner's corrections). `answers-v2.txt` and `answers.txt` are older. The longer versions in this file are notes for interviews |
| 40 hours a week, remote | Yes |
| LinkedIn, GitHub, website | The links on the resume |
| Authorized to work in the US | Yes |
| Needs sponsorship | No |
| Friends or family at Riot | None (told on 2026-12-25). Change this if you know someone by the time you apply |
| Worked for Riot before | Owner answers |
| Worked for Tencent or an affiliate in the last 12 months | No. Last month: n/a (told on 2026-12-25) |
| How did you hear about this job | Owner answers. "Employee Referral" only if someone really refers you |
| Address, languages, age, race, gender, privacy notice | Owner answers |

## Transcript

File: `applications/riot/unofficial-transcript.pdf`, downloaded 2026-12-26. It has the USC ID, so keep it out of every repo.

- It says "Master of Science in Computer Science". The resume says Game Design and Development. The owner says they transferred.
- The admission letter is `applications/riot/usc-admission-letter.pdf`: M.S. in Game Design and Development, School of Cinematic Arts, Fall 2026, dated 2026-02-19.
- Attach the letter under "additional documents" (optional on the form). It explains why the transcript says Computer Science.
- The letter is for Fall 2026, but the transcript has no Fall 2026 classes and still shows Computer Science. Settled on 2026-12-25: the owner contacted the advisor and is registered for classes in the Game Design and Development program.
- USC Spring 2027: classes start January 11. January 8 is the last day to register without a late fee. January 29 is the last day to register.
- It has no Fall 2026 classes. The short answer: Masterworks Studios in Austin, July to December 2026.

## Before you submit

The public portfolio site now says May 2028 and the right degree (changed 2026-12-25).
Use the Riot copy in `applications/riot/Weizheng_Liang_Resume.pdf`. The owner approved its content on 2026-12-25. It has the GPA, the courses, the League and TFT ranks, the TFT-style board, the melee system and the Dungball player story. It has the phone number and the personal email.
Good example for "why Technical Game Design": the Final Spark design lab, where a designer edits a Google Sheet, reloads it and replays the same battle.
