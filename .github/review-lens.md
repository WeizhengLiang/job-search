# Review lens

The autopilot reviewer applies this file from `main` to each pull request.

## Mode

shadow

## Blocking

contract

## Judge

The job seeker, a student who opens the spreadsheet each morning, decides in a few minutes what to apply to, and sends every application by hand.

## Checks

- L1 [required] An open internship that fits is not hidden or marked as closed because a source failed, answered only in part or changed its form. (source: R1, R2)
- L2 [required] A status, note, next step or file of the owner stays with its job. No run moves it to another job, changes it or deletes it. (source: R1)
- L3 [required] Two jobs with different posting numbers stay two rows. When the program is in doubt, it keeps both. (source: R1, R2)
- L4 [required] Nothing private enters this public repository: no contact details, resume PDF, application answer, statement about permission to work, or file of the private database. (source: R1)
- L5 [required] The program reads only open pages, gives its own name, and stops when a site refuses it. It never reads LinkedIn, Indeed, Handshake or a page behind a login. (source: R1, R2)
- L6 [advice] A value that the posting does not plainly give is shown as "not given", "text not read" or "Check", never as a guess. (source: R1)
- L7 [advice] A new rule for the wording of postings has a test with a sentence that a real posting uses, with invented names. (source: R2)
- L8 [advice] The remote label follows what the posting says about the intern's own work. A limit in the posting, such as office days each week or "not for interns", counts more than a general word such as "remote". A remote interview, training or event does not make the work remote. (source: R1, R2)

## Ignore

- A wording of a posting that neither the issue nor a saved posting in `jds/` contains.
- One job on two rows, when the issue does not ask to join it. The owner sees it at once, and no job is lost.
- Addresses, posting numbers and file links made up to trick the program, which no real source produces.
- Speed, while the morning run stays under 15 minutes.
- Code style, names and the wording of comments.
- A test that only the reviewer's own workspace cannot run, for example without a package, a private file or a folder that it can write to. GitHub runs all tests on each pull request. A test that fails still counts.
- A comment that names no problem, for example that a check passed or that a file or a setting stayed the same. A change that the issue asks for and that is missing still counts.

## Sources

- R1 Readme of this repository, with the rules and what each command does: https://github.com/WeizhengLiang/job-search/blob/main/README.md; license: own work; used for: L1, L2, L3, L4, L5, L6, L8
- R2 Lessons about sites, employers and postings: https://github.com/WeizhengLiang/job-search/blob/main/lessons.md; license: own work; used for: L1, L3, L5, L7, L8
