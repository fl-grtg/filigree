#set page(width: 9cm, height: 9cm, numbering: "1", header: grid(columns: 2, column-gutter: 1em, "Annual sheet", "Draft"))
#set heading(numbering: "1.1")
#set text(hyphenate: true)
#set figure(supplement: "Figure")
#show figure.where(kind: "Speed"): it => it
// Figure 1: Measured values
#heading("Results")
The lamp was measured twice.
#figure(table(columns: 2, "Speed", "12", "Mass", "1"), kind: table, caption: "Measured values of the run") <run>
#figure(rect(height: 5mm), caption: "Considerably longer explanation of the \"second\" measurement in \u{dc}bersee")
After the figure.
#strong("Note") one and #strong("Note") two.
#align(center, "Annual sheet")
#table(columns: 4, "Figure", "1", [as @run], "Figure")
#let names = ("Annual sheet": 1)
#let frame(body) = box(stroke: 1pt, body)
#frame("Passed along")
#show "LaTeX": [L#super[A]TeX]
#show regex("\d{4}"): set text(red)
#strong("Written in LaTeX by hand in 2024 and 2025")
#set text(lang: "he", dir: rtl)
#strong("שלום 2024 עולם")

#strong("مُحَمَّد")
