"""Construit src/aegis/guards/data/first_names.txt (détecteur de noms sans spaCy, ADR 0004).

Sources : listes de prénoms de Faker (fr_FR, en_US, ar_AA ; licence MIT) et une liste de prénoms
marocains translittérés courants. Les prénoms qui sont aussi des mots courants (« Will », « May »,
« Rose »…) sont retirés pour éviter les faux positifs. À relancer seulement si la liste change :
le fichier produit est versionné, l'API n'a pas besoin de Faker.

Usage : python scripts/build_first_names.py
"""

from __future__ import annotations

from pathlib import Path

from faker import Faker

OUT = Path("src/aegis/guards/data/first_names.txt")

MOROCCAN = """Mohammed Mohamed Mohamad Ahmed Youssef Yassine Karim Hamza Omar Ali Hassan
Hicham Rachid Said Mustapha Abdellah Abdelaziz Abderrahim Abdelkader Abdelilah Adil Anas
Ayoub Badr Brahim Driss
Fouad Hakim Ilyas Imad Ismail Jamal Khalid Mehdi Mounir Nabil Noureddine Othmane Reda Saad
Soufiane Tarik Walid Yahya Zakaria Amine Aziz Larbi Lahcen Mourad Najib Samir Taha Younes Zouhair
Fatima Khadija Aicha Amina Asmae Hanane Hajar Houda Imane Ikram Kawtar Laila Latifa Malika Meryem
Nadia Naima Nawal Nisrine Rajae Salma Sanae Siham Soukaina Wafae Yasmine Zineb Zahra Ghizlane
Loubna Hind Btissam Chaimae Oumaima Sara Rim Souad Samira Karima Mariam Hafsa Ilham Jihane"""

# Prénoms qui sont aussi des mots courants en anglais ou en français.
AMBIGUOUS = [
    "will",
    "may",
    "mark",
    "bill",
    "joy",
    "hope",
    "rose",
    "grace",
    "dawn",
    "june",
    "april",
    "august",
    "art",
    "ray",
    "guy",
    "sunny",
    "summer",
    "faith",
    "chase",
    "page",
    "lane",
    "gene",
    "max",
    "case",
    "king",
    "long",
    "young",
    "price",
    "rich",
    "mason",
    "hunter",
    "carter",
    "cole",
    "dean",
    "drew",
    "frank",
    "gay",
    "holly",
    "ivy",
    "jack",
    "jade",
    "jay",
    "jean",
    "jordan",
    "joy",
    "kim",
    "lee",
    "lily",
    "miles",
    "nick",
    "norma",
    "pat",
    "paris",
    "penny",
    "robin",
    "rocky",
    "ruby",
    "sandy",
    "sky",
    "star",
    "stone",
    "tim",
    "tom",
    "victoria",
    "violet",
    "wade",
    "ward",
    "warren",
    "west",
    "white",
    "april",
    "autumn",
    "bishop",
    "brook",
    "brooks",
    "cash",
    "christian",
    "clay",
    "crystal",
    "destiny",
    "dusty",
    "earl",
    "ernest",
    "fern",
    "forest",
    "gay",
    "glen",
    "heather",
    "iris",
    "jewel",
    "justice",
    "king",
    "lane",
    "lark",
    "marshall",
    "mercy",
    "miller",
    "olive",
    "pearl",
    "pierce",
    "reed",
    "rich",
    "river",
    "sage",
    "scott",
    "sterling",
    "taylor",
    "tucker",
    "york",
    "zion",
    "claire",
    "blanche",
    "aimé",
    "constant",
    "désiré",
    "marin",
    "parfait",
    "prudence",
    "clément",
]


def main() -> None:
    names: set[str] = set(MOROCCAN.split())
    for loc in ("fr_FR", "en_US", "ar_AA"):
        provider = Faker(loc).provider("faker.providers.person")
        names.update(provider.first_names)  # type: ignore[union-attr]
    names = {n.strip() for n in names if len(n.strip()) >= 2}
    names -= {n for n in names if n.lower() in set(AMBIGUOUS)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(sorted(names)) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(names)} prénoms -> {OUT}")


if __name__ == "__main__":
    main()
