#set document(title: "City Water: What the Papers Say")
#set page(width: 14.8cm, height: 21cm, margin: 1.8cm, numbering: "1")
#set text(size: 10pt, lang: "en")
#set heading(numbering: "1.")
#align(center)[#text(15pt, weight: "bold")[City Water: What the Papers Say]]

= Introduction
Rain gardens hold back heavy rain @rain. Planted roofs help as well @roofs, and both methods were compared later @rain @roofs @lost. The learning methods come from another field @deep. The peak flow is discussed in @flow. More is on https://example.org/water.

#pagebreak()
= Peak flow <flow>
#lorem(150)

#pagebreak()
#bibliography(bytes("
@article{rain, title={Rain gardens in dense cities}, author={Example, Ada and Sample, Bo}, year={2021}, journal={Journal of Urban Water}}
@article{roofs, title={Green Roofs at Work}, author={Hill, Ann and Moor, Bo}, year={2019}, journal={City Climate}}
@article{lost, title={A pamphlet nobody has scanned}, author={Forgotten, Cy}, year={1931}, journal={Notes}}
@article{deep, title={Deep learning}, author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey}, year={2015}, journal={Nature}, doi={10.1038/nature14539}}
"), title: "References", style: "ieee")
