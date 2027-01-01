#set page(paper: "a5", margin: 1.6cm, numbering: "1")
#set text(font: "Libertinus Serif", size: 10pt)
#set par(justify: true)
#set heading(numbering: "1.")
#show link: set text(fill: rgb("#2459ad"))

#align(center)[
  #text(20pt, weight: "bold")[Welcome to Typst Editor]

  _This is your own copy. Change anything you like._
]

= Write
Type on the left and watch the page on the right. Click a word on the page to jump to its source.

- *Bold*, _italic_ and `code` work as you type.
- Math is part of the text: $sum_(k=1)^n k = (n(n+1)) / 2$.
- So are citations @knuth1984 and references, such as @chart.

= Calculate
This chart is drawn by the document itself. Change a number and see what happens.

#let visits = (Mon: 24, Tue: 38, Wed: 31, Thu: 52, Fri: 45)

#figure(
  box(height: 3cm, stack(dir: ltr, spacing: 0.5cm, ..visits.pairs().map(((day, n)) => align(bottom, stack(
    spacing: 4pt,
    align(center, text(8pt)[#n]),
    rect(width: 1cm, height: n * 0.4mm, fill: rgb("#2459ad"), radius: 2pt),
    align(center, text(8pt, day)),
  ))))),
  caption: [Visits per day, #visits.values().sum() in total.],
) <chart>

= Try this next
+ Select some text and leave a comment.
+ Open *Versions* to compare and restore.
+ Open *Export* and save this document as PDF.
+ Open this page in a second tab and type in both.

The demo ends after about ten minutes without activity and deletes everything in it. It has no internet access, so paper search and Typst packages may not work here. To keep your work, #link("https://github.com/fl-grtg/typst-editor#quick-start")[run the editor yourself].

#bibliography("references.bib")
