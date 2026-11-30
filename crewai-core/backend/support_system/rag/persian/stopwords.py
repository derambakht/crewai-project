"""Stop words removed from keyword (BM25) terms only.

Persian words are stored already folded (see normalizer.fold_lexical): no ZWNJ,
no madda/hamza variants, so they can be compared with folded tokens directly.
"""

PERSIAN_STOPWORDS = frozenset(
    """
    و در به از که این را با برای تا آن یا هم نیز اما ولی اگر چون چه چرا کجا کی
    است هست نیست بود بودند باشد باشند شد شده شود میشود میشوند نمیشود کرد کرده کند
    کنند میکند میکنند کنید کنیم دارد دارند داشت داشته خواهد خواهند باید نباید میتوان
    توان بر روی زیر پیش پس بین درباره مانند مثل همه هر هیچ چند بسیار خیلی بیشتر کمتر
    من تو او ما شما انها ایشان خود خودش خودم این ان اینها انها همین همان چنین چنان
    یک یکی دیگر دیگری ای ایا اینکه انکه وقتی زمانی حتی فقط تنها نه بله
    شان مان تان ام ات اش ی
    """.replace("آ", "ا").split()
)

ENGLISH_STOPWORDS = frozenset(
    """
    a an the and or but if then else of to in on at by for with from into onto
    is are was were be been being am do does did done has have had having
    it its this that these those there here as not no so than too very can
    will would should could may might must i you he she we they them his her
    their our your my me us what which who whom when where why how all any
    each other some such only own same just also about after before over under
    """.split()
)
