"""Compact Fibonacci-sphere real-world Earth landmask & coastline dataset for the 3D Globe.

Generated from NOAA GLOBE satellite land-mask data (~2027 uniformly spaced spherical
land dots packed as 3-byte big-endian records: 10-bit quantized lat, 11-bit quantized lon,
1-bit coastline flag). Zero runtime dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass

EARTH_DOTS_COUNT: int = 2027

EARTH_DOTS_B64: str = (
    "NbWVNYRRNXZdNVUYNSPUNRXgNQfvNPSdNMVkNJYvNHToNFOlNEWyNEsRNDJhNCRtNAU2M+PxM9X+M9tfM9KtM6N1M5WCM5rj"
    "M3ZLM2UGM1pnM0XOMzsuMzJ9Mxv3MwVSMwqyMvQPMuYdMut7Mso3MrOTMrWgMqr+MqJPMpm7MpvHMoUkMnqCMnyQMmPfMmXs"
    "MltKMlKaMlf7MkoHMkwUMjNjMjVwMirOMizdMiQsMhDbMhuYMgLmMgT1MgpSMfxgMeW8MescMdfLMd0oMdnXMdEnMcvkMcM1"
    "Mb3zMbVAMbqgMbHvMaysMaCrMZtoMZK5MZgWMZ13MYokMYFyMYwwMYOBMXWOMXrsMXI8MWz6MWRIMWmpMWD2MVu0MVMFMVhj"
    "MV3CMUUTMUpwMUHAMUx+MTPNMTktMTs4MSKIMSfmMS1GMSn0MRFEMRwCMRNRMQ4OMQVeMQq8MQIMMPzKMPl4MPDJMPuGMOLU"
    "MOg0MO2SMOpAMNGQMNxOMNOfMNj8MMBNMMsKMMJYMMe4MM0WMLnEMLEUMLZ1MLvSMKMiMK3gMKUuMKqOMKHcMJyaMJlIMJCZ"
    "MItWMIKmMI1kMHoSMHFgMHweMHNvMGjMMGraMGIqMGeJMFzoMFQ3MFmWMFDkMFZFMFuiMELyMEhRME2wMEpeMDGuMDxsMDO7"
    "MDkaMCsmMCJ2MCfVMC00MBniMBEyMBvwMBM+MBieMA39MAVMMAqqMAH6MAy4L/QJL/lmL/C3L/t0L/LCL+giL+2AL+ouL+F+"
    "L9w8L9jqL9r4L8JGL8enL80EL8RVL8myL8ECL7vAL7MQL7huL73PL7UdL6p8L6HKL6yIL6k2L5tEL5KUL5fzL51TL4oAL4FP"
    "L4wML4NdL3i6L3rIL3IYL3d2L3zWL2QlL2mEL2DSL2uQL2LgL1g+L12fL1pML1GcL0xaL0kIL0sUL0JkLznQLyveLyMsLyiM"
    "LyqYLyHoLxdHLxynLxlULxClLwtiLwKwLwgQLw1vLwocLwFtLvwqLvjYLurmLuI0LueULuzzLuRDLumgLuDwLtuuLtL8Lthc"
    "LtpqLsG5Lsx2LskkLrsyLrKALrnuLqv6LqNLLqioLpq2LpIGLpdlLpQTLplyLpDBLot+LoLOLogtLno6LnbpLnxILnj2LmsC"
    "LmJSLmRfLmm+LlvMLlMaLlh6LkqGLkHXLklCLjtQLjKeLjf/Lj1dLjoKLiwYLiNnLijGLirULhIiLheDLhQwLhmOLhDfLguc"
    "LgLqLghKLgpYLfxlLfkSLfsgLeJuLe0vLeR8LencLdvoLdM4LdiWLdqkLdHzLclgLctsLcK8LbgaLbooLbbXLbw2LaOFLajk"
    "LarwLaJALZRMLZmsLZu6LZMILZhoLYp0LYkwLXs+LXKMLXftLX1LLXSbLWn4LWwGLWNULWi0LVrCLVIQLVQeLVl8LUuKLULY"
    "LUg4LUpGLTb1LTxTLTOjLTkALTsOLTJcLSe9LSRqLSnKLSvWLRMmLRiELRqSLQlOLQtaLQKqLQgILPoWLPbFLPwiLPNyLPjS"
    "LOreLOIuLOeNLOQ6LOmaLNumLNL2LNhWLNpiLMxxLMO/LMkeLMssLMJ6LLfaLL05LLSILLnmLLv0LLNCLKiiLKqwLKH/LKdf"
    "LKQMLJlqLJt4LJLGLJgmLJTVLIo0LIbjLIxALIOQLIjuLHr8LHJKLHeqLHRYLHm4LGvELGMULGhyLGqALFPdLFk8LFtILFKY"
    "LFf2LESkLEoELEwQLENgLEjALDrMLDIdLDd6LDQoLDmILCuULCLkLChELCpQLBb/LBxeLBOsLBkMLBsYLBJoLAfILAR3LAnU"
    "LAviLAMwLAiQK/qcK/dMK/P6K/lYK+tmK+K0K+gUK+ogK9wuK9N+K9jcK9rqK9I4K8eYK8RGK8mkK8uyK8MCK8hgK7puK7cd"
    "K7x7K7PKK7koK6s2K6KGK6fkK6STK6nyK5v+K5NOK5isK5q6K4doK4QWK4l2K4uCK4LSK4gwK3ThK3o+K3xMK3OaK3j6K2sG"
    "K2JWK2e0K2RkK2nCK1vQK1MeK1h+K1qKK1c4K0yZK0PoK0lGK0tUK0KiK0gCKzoOKzwcKzNsKzjKKyrYKyeGKyQ0KymSKyug"
    "KxLwKxhOKxpcKxcKKxxpKxO4KwkWKwskKwJ0KwfSKwngKvvsKvM8KviaKvqoKudWKuQEKulkKutwKuLAKugeKtosKtw6KtOI"
    "KtjoKsr0KsJEKseiKsRTKsmwKru+KrMMKrhtKrp4KrcmKqPWKqk0KqtCKqKQKqfwKpn8KpwKKpNaKpi4KprGKod0KoQiKomA"
    "KouOKoLeKnpKKnxXKnOmKnkEKmsSKmJiKmfAKmRvKmnOKlvaKlMqKliJKlqWKldEKkPyKklSKkteKkKuKkgMKkoaKjwoKjN2"
    "KjjWKjriKjIzKiQ+KimeKiusKiL6KihbKhpmKhcUKhPCKhkiKgswKgJ+KgfeKgnqKgv4KfNGKfimKfq0KfQQKfluKet8KeLK"
    "Keo4KdxFKdOUKdjyKdsAKdJOKdevKcm8KcvIKcMYKcqEKbyTKbPgKblAKbtMKbKcKaf6KaoIKaa3KawWKaNkKajEKZrQKZd/"
    "KZQsKZmMKZuaKYLoKYpUKYcCKYOwKXkQKXseKXJsKXfNKXnYKWvmKWM0KWqiKVP+KVlcKVtqKVK4KVgZKVomKUbUKUOCKUjg"
    "KUruKUI9KUedKTmqKTu2KTMGKThlKSpyKSchKSPOKSkuKSs6KRKKKRfoKRn2KRwEKRNSKRizKQq+KQQaKQl6KPuIKPLWKPg3"
    "KPpCKPbwKPOeKOj+KOsMKOJaKOnGKNvVKNMiKNiDKNqQKMPsKMlKKMtYKMKmKMoUKLbCKLNwKLjOKLrcKKmYKKulKKL0KKhS"
    "KKpgKJO8KJkcKJsoKJJ4KJfXKInkKIvxKINAKIigKHqsKHQIKHloKHt0KHLEKGglKGowKGbeKGOMKGjsKFr6KFJIKFm0KFMQ"
    "KEhwKEp+KEyLKEPaKEk4KDtGKDKUKDf1KDoCKDaxKDNeKCi8KCrKKCmGKBuTKBLiKBhAKBpOKBb9KBOqKAkKKAsWKAJmKAnS"
    "J/MuJ/iOJ/qaJ/P2J+lWJ+tiJ+KyJ+gTJ+oeJ9bNJ9N6J9jaJ9rmJ9eXJ8miJ8L+J8hfJ8pqJ7x5J7PIJ7kmJ7s0J7KCJ7fj"
    "J6nuJ6v9J6NMJ6iqJ6q4J5dnJ5lyJ5uAJ5LQJ5gvJ4o8J4OYJ4j2J4sEJ4JVJ3nAJ3McJ3h7J2qIJ2c3J2PkJ2lEJ2tQJ2Kg"
    "J1oMJ1NoJ1jIJ1rUJ0mQJ0ueJ0LsJzpYJzcHJzxnJzO2JzkUJzsiJyJwJyncJyM6JyiYJxqmJxdUJxQDJxlgJxtuJxK+Jwoq"
    "JwbZJww3JwOGJwjkJvryJvmuJvMKJup2JuckJuPSJukyJus+JtKOJtn6JtNWJti2JsrCJsl+JsuMJsLaJrpGJrb1JrxVJrOk"
    "JrkCJqsQJqnKJqMoJqiGJpqUJpdCJpPxJplOJptcJoKsJooYJobHJowlJoN0JojSJnrgJnmcJnuoJnL4JmpkJmcSJmPAJmkg"
    "JlssJlJ9JlfbJlnoJlNEJlikJkqwJkdeJklsJkt6JkLIJjo0JjbiJjOQJjjwJir+Jim4JivHJiMUJih0JhqCJhcwJhk8JhtK"
    "JgKZJgf5JgoGJga1JgNiJgjAJfrOJfd8JfmKJfuWJfLmJfhFJepSJecAJeOvJekOJesaJdnWJdMyJdiSJcqeJcdMJclaJcto"
    "JcK2JcgXJboiJbbQJbN/JbjeJbrsJaeaJammJau1JaMCJahiJZpwJZceJZPNJZkqJZs4JZKHJZfmJYn0JYNRJYiuJYq8JXdq"
    "JXl4JXuEJXLUJXgyJXpAJWbuJWsIJWe2JVnEJVMgJViAJVqMJVc6JUlIJUtWJUKlJUgEJUoQJTa+JTjMJTraJTeIJSmUJSui"
    "JSLwJSpeJScMJRkYJRsmJRfUJRniJQM/JQicJQqqJQdYJQlmJPtyJPLCJPggJPouJPbcJOjrJOr2JOekJOmyJNu/JNMOJNhv"
    "JNp6JNcoJNPXJNk3JMtCJMKTJMfyJMn+JMasJMi6JLrIJLd2JLmCJLuQJKLeJKg+JKpMJKb6JJsUJJfCJJnQJJMtJJiKJIqY"
    "JIdGJIlVJItgJIgOJHocJHbKJHjYJHrkJGeSJGmhJGutJGL8JGhdJGpoJFcWJFswJFfgJEnsJEaaJEioJEq0JEdkJDlxJDt+"
    "JDLNJDgsJDo4JCboJCj1JCsCJCewJCm8JBMaJBh5JBqGJBc0JBPjJAtOJAf8JAoKJAa4I/jEI/rSI/eAI+ubI+LqI+hII+pW"
    "I+cEI9seI9fMI9naI9aII9M3I9iWI8qiI8dQI8QBI8tsI7gaI7omI7bUI7jiI7rwI6eeI6mrI6MII6hnI6p0I5ciI5kvI5s8"
    "I5fqI4n4I4amI4iyI4rAI4duI3uJI3g2I3pEI3byI2kAI2sMI2e6I2nII1Z2I1MkI1qRI1c+I1lNI0taI0gII0oUI0bCI0jQ"
    "IzreIzeMIzL3IyhUIypiIycQIyO/IykcIysqIxfYIxnmIxaUIxigIxquIwdcIwgkIvoyIvbgIvjuIvr6IveoIuZlIuMSIuhz"
    "IucsItk6Itf2ItoCItawIsi+IsrMIsd6IrhCIrpQIrb+IrkKIqsYIqfGIqaCIqMxIpdKIpP5IogSIoogIobOIojcIoroIneW"
    "InMAInhgImcaImkoImfkImnwIlaeIlitIlq7IldoIkgwIko+IkbsIkObIjj4IjsGIje0IjZxIiMeIih9Iic4IilHIitTIhgA"
    "IhoOIha8IhjKIgrWIgeEIgQzIghOIfcIIfkWIfslIffSIeaMIeM6IedWIdQFIdgeIdosIdbaIcOIIcjmIcr0IceiIbhqIbcm"
    "IafuIan8IaaqIaNZIai5IZrFIZdyIZg8IYb2IYkEIYsQIYfAIXZ6IXMpIXiJIXdEIWgMIWoaIWbIIVN2IVjUIVriIVeQIUhY"
    "IUcUITsuITfcITnrITaYITNHISdgISgqIRbkIROTIRjyIRr+IReuIQZpIQvJIQh2IQcyIPf6IPoGIPa2IOjCIOd+INhGINcC"
    "INOxIMscIMfKIMaGIMiTILdOILgWIKolIKbSIKOBIKjhIKrsIKeaIJhkIJceIIs6IIfoIIn1IIaiIHdsIGg0IGbwIGOfIGsL"
    "IFe4IFZ0IFvTIFiAIEc8IEgEIEoSIDbAIDeIIChSICcMICO9IBsoIBfWIBaQIBieIAdaIAgiH/beH/emH+huH+cqH9tFH9fy"
    "H9oBH9auH8d2H7hAH7b6H6sXH6fEH6Z+H6vfH6iMH5dIH5gQH4ofH4bMH4rnH4eUH4RDH3hcH3cYH2szH2fgH2SPH2acH1iq"
    "H1dkH0guH0boH0j2HzeyHzRhHzh6Hyc2Hyf+HyoNHxa6HxjHHxeCHxQxHwhKHwcGHvshHvfOHvR9HvaLHvvrHviYHudSHugc"
    "HtopHtbWHtjkHtegHsROHshoHsckHsPTHrfsHrSaHraoHqi0HqdwHqQeHpg4Hpb0Hoe8HoRqHoiGHndAHngKHnS5HmbEHmjS"
    "HmeOHmQ8HlhWHlcTHkfaHkSIHkiiHjdeHjQNHjgmHio1HibjHijxHir9HieqHiRYHhh0Hgf4HgSmHgazHfjAHfd8HfQqHfuX"
    "HfhEHecBHefIHdR2HdiQHddNHcgUHcTCHcbRHbjcHbeYHbRGHahgHZfkHZSUHZiuHYdpHYQYHYuFHYgyHYTgHXsJHXe2HXRk"
    "HWh+HVgCHVSwHVjKHUrZHUeGHUQ0HUhOHTT/HTfSHSSCHSicHSQHHRtzHRggHRTOHQekHQRSHPhsHOfwHOSeHOi4HOd1HNQi"
    "HNuOHNg8HNTqHMsTHMfAHMRuHLiKHLPzHKthHKgOHKS8HJeSHJRAHJhaHJUJHIfeHISMHHimHHQQHGt8HGgqHGTYHFsBHFeu"
    "HFRcHFvLHFh4HEtPHEf8HDSqHDeAHCQuHCubHChIHCT2HBsfHBfMHBR6HAiUHAP+HAtqG/gYG/TGG/w1G/ODG+ecG+RKG+u5"
    "G+hmG+UVG9fqG9SYG8dvG8QcG7uIG7g2G7TkG6sMG6e6G6RoG6iCG6UxG5PtG5tZG5gGG5S0G4eKG4Q4G3hUG3UCG3xvG2fY"
    "G2SGG1VPG1QKG1t3G1gkG0TSG0w/G0eoGzRWGzhwGzUeGzyLGyf0GySiGywPGxVtGxd5GxQmGxuTGwhCGwTwGwxdGwsWGvfG"
    "GvR0GviPGvU8GuypGuP4GugSGuTAGtWJGteWGtz1GtREGsheGsUMGsx4GrfiGrSQGrVaGqQUGqguGqTeGpeyGp0TGpRiGoh8"
    "GoUqGoyWGoPnGngAGnSuGmV2GmeFGmzjGmQyGmhMGlT6GlfQGkR+GkVIGky0GjQCGjgcGjTMGiWUGiegGiRQGhhqGhUYGhyE"
    "GhtBGgfuGgScGgVkGfQgGfg6GfToGee+GeRsGdiHGdU0GdyiGdPxGctdGcgKGcS4GbWCGbePGbQ8GbhYGaUGGaxzGafcGZSK"
    "GZVSGZy/GYQOGYt7GYgoGYTWGXWfGXesGXRaGXvHGWh0GWUiGWyRGVf4GVSmGVVwGUzdGUQqGUhGGUT0GTfKGTR4GSvlGSiT"
    "GSVAGSP9GRgWGRTEGQWMGQebGQRIGQhiGPUQGPfmGOSUGOVeGNQYGNg0GNTiGMe4GMRmGLiAGLUuGLybGKgEGKSyGKV6GJQ2"
    "GJhQGJT+GIfUGISCGHVMGHQHGGgiGGTQGGw9GFemGFRUGFhuGEUcGEfyGDSgGDVoGCQkGCg+GCTsGBxZGBfCGBRwGAiMGAU6"
    "F/gQF/S+F/wrF+eVF+RCF+hcF+UKF9fgF9SOF8VWF8QTF7gsF7TaF7xGF6j1F6ewF6ReF5h4F5UoF5yVF4f8F4SsF4V1F3Qw"
    "F3hKF3T4F2fOF2R8F1vpF1iXF1VEF1yxF0gaF0TIF0w0FzjjFzeeFzRMFyhmFyUWFxfqFxSaFxwGFxViFwg4FwTmFvxSFve8"
    "FvRqFuvXFuiFFuUyFuyeFtgIFtS2FtwiFsjRFsV/FseMFrhUFrUCFrxxFqfYFqSGFqv0Fq4BFqVQFpy9FpgmFpTUFoxAFojv"
    "FoeqFoRYFnhzFnUgFnyMFmf2FmSkFmwQFlVtFkhCFkTwFkxeFjfGFjR0FjviFjU+FiyqFigUFiTCFhwuFhjcFheYFghhFgUO"
    "Fgx6FffkFfSSFev+FeVaFezJFdgwFdTeFdxMFce0FcRiFcvQFbUsFbyYFbgCFaSwFawcFajLFZuhFZhOFZT8FYxoFYfSFYSA"
    "FXvsFXVIFXy0FWgeFW1/FWTMFWw4FVjpFVeiFVRRFVu8FUUaFUyGFTfwFTSeFTwKFTVnFSzSFSuPFSg8FRTqFRxWFRfAFQRu"
    "FQvaFQU3FPyiFPgMFPS6FOwmFOjWFNuqFNhaFNUIFNx0FMfeFMSMFMv4FLzAFKt9FKgqFKTYFKxEFJeuFJRcFJvIFIUlFIyQ"
    "FIf6FHSoFHwUFHjDFGzeFGuYFGhGFGT2FFxiFFfKFFR6FEvmFEyuFDgYFDTGFCwyFCz7FCRLFBu2FBUSFBx+FAfoFASWFAwC"
    "E/zME+uHE+g0E+TkE+xQE9e4E9RoE9vUE8ycE7gGE7S0E7wgE6zoE6ukE6UAE5xsE5fWE4SEE4vwE3y6E3giE3TQE2w+E2en"
    "E20HE2RUE1vCE1UfE0yKE0f0E0SiEzwOEzzWEyuSEyhBEyTuEyxaExfEExRyEwveEwyoEvgQEvS+EvwsEuz0EuRDEtuwEtUN"
    "Etx4EsfiEsSQEsv8ErzEEqgvEqTcEqxIEpRgEpvMEoyWEnf+EnSsEnwbEmziEmueElT6ElxmEkfQEkR+EkvrEjyyEjgdEiTK"
    "EhROEhu6EgyCEffsEfSaEezQEdToEdxVEce/EcRsEcvZEbygEbgLEaS4EZztEZQ9EZupEYxxEXfbEXSIEWy+EVTXEURaETyO"
    "ESSmERzbEPR2EOysENTFEMRIEKSUEJzJEHRkEG3fEGybEFSzEDQ3EBSCEB39D+RSD5RwD43rD1RADyzDDwReDsQvDqR7DnRM"
    "DjQdDi2XDhRpDdQ7DXRWDTQpDNREDJQXDDQyC8RRCxQ/"
)

# Subtle warm orbital city-light hubs (lat, lon) for visual depth on the 3D globe
NIGHT_CITY_HUBS: tuple[tuple[float, float], ...] = (
    (52.5, 13.4), (48.9, 2.3), (51.5, -0.1), (40.4, -3.7), (41.9, 12.5),
    (52.2, 21.0), (50.4, 30.5), (55.8, 37.6), (59.9, 30.3), (41.0, 29.0),
    (32.1, 34.8), (30.0, 31.2), (35.7, 51.4), (25.2, 55.3), (24.7, 46.7),
    (28.6, 77.2), (19.1, 72.9), (39.9, 116.4), (31.2, 121.5), (22.3, 114.2),
    (25.0, 121.5), (37.6, 127.0), (35.7, 139.7), (1.3, 103.8), (-33.9, 151.2),
    (40.7, -74.0), (34.1, -118.2), (41.9, -87.6), (43.7, -79.4), (19.4, -99.1),
    (-23.5, -46.6), (-34.6, -58.4), (6.5, 3.4), (-26.2, 28.0), (-1.3, 36.8),
)


# Natural Earth 110m simplified coastlines & internal country borders packed as 3-byte
# big-endian vertices: bit 23 = moveTo flag, bits 22..12 = 11-bit lat, bits 11..0 = 12-bit lon.
# Faded in progressively on 3D globe zoom (Semantic Zoom) with zero CDN dependencies.
COASTLINE_VERTEX_COUNT: int = 2907

COASTLINE_PATHS_B64: str = (
    "s4/qM3/wMx/vMx/hM2/gM6/lM4/qtJAANDAAtA/4M+/xNC/vNJ//7GREbLRNbLRcbCRPbGRE87R0dBRodGRodFSIc8Scc7R0"
    "7CRubFRybCR6a8R1bCRu9UPXdQPQdUOydZO4dcPJdUPX9xPUdxO6d1O3d0PNdxPU9/Ozd7PBd3O9d1Otd3OjeAOed/Oz9OQV"
    "dTPkdePfdjPTdoOvdtOzdpPtdlP3dhP1dbQJddRldYRxdURzdORbdOQV94MOd2MedwMFdzL0d4MO+AMRd9Mgd7L/eAMR5HWH"
    "Y2V5Y6WBY3WJYzWFYwWfYnWcYpWkYcWpYSWkYUWXYdWaYfWXYVWJYVWDYaWLYdWAYdVdYgVcYkVjYnVeYuVnZAVzZLWEZKWJ"
    "ZHWH7kRFbcRfbXRgbURwbRRmbTRVbYRObNQzbTQvbSQfbYQpbrQvbqQ3blQ5bkRF82R/c7SKcwSzcrS1ctTKcmTWciTxcSUG"
    "cNTxcDUeb5Uub4VAbwU8bjUobyUJbxT6brT4bcUYbQUgbIUcbUTxbAUPbETwbLTYbQTKbUTObfSsbcSsbaSMbeSCbmSJboS2"
    "bsSybyS2b9TFcGS+cPSVcSSccdR9cZRjcgQPckQFcpQRcpQBc1P9c/QGdEQSdHQvc/Qnc4QwdCQ6dGRXc6RrczRpc2R/9LPN"
    "dHP6czPPczPCdDO7dLPN9hKKdxK1dyLWdqLUdmLLdfKZdhKK5mIaZnIlZaIhZRIrZfIWZoIVZmIa+FNQeAOFd1OSd7NTd+Ne"
    "eBNQeFNQ4nKDYrJqY2JbY4JPZBJLY7JpYnKD9OKZdLLGdDLec4KzcwKlcrKlcmKHcrKBcxJndFJ+dMJzdOKZ9eM1dfNLdaNN"
    "dUNGdOMDdOLydRLwdWMIdXLFdlLfdaMndlMXdpMhdoMtdeM18/NEc6NRcnNbccODcXOCcWNvcSN2cNNycSNKcLL3cQLwcSLX"
    "cbLJcgMBciLCcmK8cqLXctKxc6LDdBLhc/Ltc6Lnc9MAc3MQc9Mdc6MocuMxczM3c/Mvc/NE86OJdCN8dHOKdGOsdDOvc+Ok"
    "c5O1cuOzcqOhc4Nyc8Nyc6OJ9ENDdCNbc7NRdDM/dEND9oOfdjOodUOjdTOQdVOEdcOEdbNydkNxdoOf+UO7eYPPebPKecPk"
    "eWPzeRQZeJQieGQvd6QLd6Pfd/PTeDPTeGPceGPHePOzeUO7+jPuerQzeoRNeuRWexR5eyTDerVAeoU/eeT+eeUXeUTpeLTW"
    "eGSVeESkeCScd9SmduR0drSJdpSKdiRrdlQGdrQEdtQZd1QUdxQ5d5Qpd7QXeCQ0eGQ4eKQneQQjeORLeTRceTQbeXQHejPu"
    "7+Sob7SUcASRcGSWcISgcFSpb+So8WO5cRPAcNO4cVOQcdOicWO543UiY1U0YuVAY3Ui4WUnYRUrYQU+YKU0YPUmYTUjYWUn"
    "zkEYTdEfTXEVTgEQTmETTkEYzsERTpEMTtEJTsERzwEITvECTwEIz2D6TxD+TyD5T1D3T2D6z8DrT4DqT6DmT8Dr6uCaatCj"
    "apCkanCdasCPauCa6TExaOE9aFEoaIEiaNEgaTEx7VBebPCBbMB3bQBgbVBevW7IPM7NPJ7KPU7FPg6xPj60PW7Iu965O46m"
    "O+6XPC6YPB6oPH6rPB6sPB6zPJ68PQ67PQ7CPI7EO965vD7gO17uOy7tO17lPF7dPD7gvi5DPU5sPI56PB58O66PO06SOz6H"
    "Or6KOk6UOY6bOY6iOT6hOK6zOH6yOM6SOk59Op5uOi5dOZ5fOV5WOY5EOh46Oj4uOg4rOg4dOp4iOs4pPC4gPN4BPX3wPR3o"
    "Pa3mPf3dPj3xPm3wPm3gPt3bPv3RP13MP73hP330Pg35PZ4EPl4OPs4bPi5Dux32O631PC35O538Ox32vg2/Pc3MPU3QPY3G"
    "PZ2uPf2xPg2/vU2jPW2bPb2ZPc2kPY2nPU2jwY2vQS2wQR22QM23QC23QE2xP92vP320P12xQL2pQY2vwJ12QK2DQS2OQQ2Q"
    "QE2HQC1+QC1XP61VPv1fP11lP516Pz16P111Pq1mPb1wPX1uPK15PD14O/1yPD1uPN1zPI1oPL1lPQ1nPX1fPi1gPe1YPB1Z"
    "O/1SPC1NPN1RPY1PPY1KPg1GQB1TQO1fQJ12uL1YOT1JOV1TOO1dOL1Yue1kOj12Od10Ob1UOf1UOi1dOe1kug1BOh1IOc1L"
    "OZ0vOf0zOj09Og1Bu2zSOyzTOxzpO2zrOx0AOp0FOn0WOg0kOc0XOh0KOnzPOyyuO8y2O2zSvzyjPlypPkyxPdy2O9yzO9yn"
    "PQyOQCxpQUxhQ4w8Q+w7Q7xUQXx4QXyEQPyNQBydP3yYPzyjmpTzGbT9GRUcGMUWGLUMGPUGGHT4GITsGUTJGnSuGZTXGmTg"
    "GqTrGpTzzNTQTNS3TQSxTUSyTRTFTUTJTdTETfS8TiS/TiTaTTT2TPTyTRTkTOTdTRTcTITTTNTQ+ZwqebxDeLxzeBxwd/xX"
    "eHwlePwceRwNeZwq+FyRd/yud6yrd2xreFx/eFyR9h4rdb5ydS5pdQ4sdX4Wdf4cdh4r9Y6WdV6ydR6ldW5+da6AdY6W9C42"
    "dH5PdA5hdC42+Un+eWoleToneYo5eVpKeNodeQoQeUoXeUn+9GpgdQp7dVp4djq3dqsHdmsPdXq8dNqZc3p2ctp4ckqOckpi"
    "cppfcspKcypJc1pUc7pUdFprdGpg5i5ZZM5dYs5tYw5cYg5VYU5gYM5gYT5XYK5QYr5OZD5RZO5KZe5LZj5WZo5RZq5WZi5Z"
    "8tAAcqAcclAA8k/zco/x0wR9UxSKUuSKUsR+UwR90zSLUuSUUmSSUzSL0eSGUeSKUOSOUXSEUeSGmyVHG5VVG2VfG6VmG1Vv"
    "GuVcGyVXGtVNGyVH+KiseNiweOjBeBj1d9jYd1jSdyjIdpjCdpi1dvicd0imeAh/eJh2eNiVeJiceKis+Ok3eIkmeGkFeIjk"
    "eRjFeUjoeRj5eVkEeOk391kZdwj/dzjrd2jzd5jsd8kEd3kId1kZ+rXseyYSexY6e2ZIe1bLescSeob9emaVeiblelb7ehcE"
    "eab4ejdMehduecd1eRdAePcbePc2d/cfdycgdrctdncJdhcedXchdWcUdMcjdMcKdHcXdDcTdBbzc5cCc0cCc5brc2blcscE"
    "cjcIchb0csbdckbhcebUcdcBcKbEcGaWb2Z6buZiboY7bhYxbZYxbRYrbIYYa/YdarYSaqYCa0Xxa0XabTW0blWtbvWdb4Wh"
    "b8WacJWlcNW2cbW9cTWfcXWRcfWRclWVciW3ctWZcuWEc5WRdRVzdWVldaVldhVHdgT0drTTdvUId3S+d7S/eGUUeLUYePT6"
    "ecU8ehU3emV1emWYejWkepXCegYFemXqerXsnXsQHPsiHKsfHJsNHXsQuV2OOM2HOL18OW2COd2OOg2oOV2O3khjXphqXfhs"
    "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"
    "OE83OE8vOL8rOI80uS8vOQ8tOh8iOh8mOS8vuP8lOQ8aOW8YOP8luk8XOe8bOr8HOk8Xuw77Os8AOu74O070Ow77o4/cIq/S"
    "Il/JIq/CIz/JI6/FI++5JC+5JG/BJW/DJ3+rJ4+vJu+/JY/KJg/KJd/PJU/RJQ/iJU/oJT/uJC/oJC/fI4/coQ+JIc+aIu+l"
    "Iz+tIp+yIu+6Ip++Ik++IS+sIN+wII+eH1+UHt+GHy9nH29mH+9sIQ+Jov6PIv6WIh6XIU6SIX6OIP6GIQ59Ix5uIs6AIv6P"
    "qR2aKJ2FJ+1+J91TJx0+Jx0uJ70cKB0cKF0kKR0lKw0cLW0JLS0OLc0KLU0TLq0JMA0NMI0SL/0TMH0YMU0vMg1eMx1uM71v"
    "NF13M718M92AND18NI2ANG2FNO2GNe2VNc2aNi2lNW20NV3CNc3ANx3NN23kN83jN/3bOB3hN04DN54QNz4VNo4KNV4FM246"
    "M65CNF5GNU5LNy5LOG5VNa5lNe5sNV51Mo6BMY6dMB6mME6rL/6vMB6yL160Lg7KLJ7NLA7SKY7LJ561Jh6rJW6qJS6WJE6A"
    "JL5vJR5xJG5hJP4/JW44Jl4zJr4jJw4mJ44kJx4eJv4UKB4gKJ4fJ84PJz4KJ34BJ94CKK31KN33KZ3VKR2axVuiRJugRDuR"
    "RMuMRduKRvuPRpuXRVuizOzdTSzTTczTThzZTkzsTfzuTUznTOzd0V1pT51dUL1WUf1mUc1rUV1p2xinWyiwWgirWriNWxiO"
    "Wxin3RhjXUhoXMhvW9htW6hkW9hfXRhcXRhj5+iMZ4iQZviJZ1h9Z6h8Z+iM5ke5Zce7ZSeyZLeeZNeOZZeXZkeRZyepZzez"
    "Zse/Zke55ffcZlfeZtfWZyfGZ3fKZ6fGZ1fAZ/e/aFe6aRe+aafHaafdaOfRaQfpaGfmZ8fcZ7foZtfzZrf7ZZgFZXgTZQgR"
    "ZNgLZHgQZBgGZAfeY7fWY6e+ZGfOZIfZZKfHZPfEZSfPZYfJZgfLZffc7zdabsdYbkdlbbdWbScrbXb9bccIbhbvbkcDbncD"
    "bqbrbxbybzcEbrcVbxcnbuc1b0dIbzda2zosWrovWjpCWkpkW6pkW+pcXGpeXHpXXQpZXOpkXRpuXfpjXcpZXTpYXmpVXqpI"
    "X7o8X6pHYCpHYCpbYUpbYXpGYPouYIopYHoeX7oTXwodXoocXNo0XJo9XIozWzosyQ1eSZ1YSY1iSU1mSK1jSQ1exx1yR712"
    "R818R016R/2DR02CRm13Ru1wRx1yxf2dRR2fRH2bRS2XRN2RRE2VQ/2SRG2FRO2BRT2FRZ1+RO1sRR1qRb1vRi18Rd2ARg2J"
    "Rl2LRm2TRu2SRp2bRf2dxp1DRf00SB1PR41RRp1DzP1vTK1tTC1xS41uS11nSi1oSj1zSc2BSO2DSa12SV1zSc1sSd1cSl1g"
    "Sn1cSj1bSv1US61TS21YTS1dTP1rTS1uTP1vyB1sSH1qSD14R+14R21rSB1syK2TR92WSA2OR12RRz2LSC2FSB2MSG2MSO2F"
    "SO2QSK2Tw90hRO0vRO00RE06Q91LQ51KQ41DQy1FQv08Qk02Qa0+QU08QK1JQI08P204Pv0tPS0pPW0nPR0aPY0WPc0IPYz6"
    "Pdz2PezlPtzkP6zYQPzYQWzfQSznQVzwQezyQj0FQ90h295NWy5DWX5BWP47WK4sWJ4YV84IWA4BWJ4AWB3RV43dVl3VVg3O"
    "Vl3JVv3LVy3EV63AV+3KWS3kWW37WU4HWo4TWi4aWy4xXA45XN43XU47XW5IW95N3z5sX451Xr53Xo5mXd5cXl5KXY5EXY44"
    "Xk42Xs48Xt5IYG5OX65cXz5s183hWD3oWC3uWG3zWA38V532V93xV63sVz3pV33hV83hiIXWCKXtCDYMBxYTBmXBBrWXBvWZ"
    "B2W7CIXWhvUNBtVAB2VOBxVaBmVTBnUiBvUNjVS3DWTMDpTPDwTgDeTyDTT2DLTxDHTXDHTIDMTODJS0DMSrDRSqDVS3jON0"
    "DNOzDHO5DHOFDON0i6KNC+KPC6KrC8K5C1KoC6KNi8JYC/JgC3J9C8JYiCC5CGDACEDVB9DpB3DsB2DXCCC5g8AABDALA/Af"
    "BDAvA+BABEBRBGByA+CUA1D5A4EaAyFmA4GkA+GmBBFVBFFLBIEsBWE3BaE1BlEHBmE9BjFOBuF+BzF6B5FbB8EZCID6CVD2"
    "CQEGCTErCOE0CPFGCaGCCiF9CmGACoGPCkGWCzH9CxKuC2LHCzLWC5LvCuMCCxMOCoM4CrNXCnOHCsONC0OAC1NxC5NrDGNk"
    "DCOYC7OoC6O4C/PkC+P/DGQJDBQSDAQtC8Q2C4RhDARuC2ScDBTvDET6DMUEDnT0D0T/ECT9EHUDEgUzEwVuEtV1EjVgEkVO"
    "EfU+EXU3EPU9ELUqD7UVDyUfDsUxDbVAC/VNC5VMCoUjCdTmCYTcCXSRCTSUCKS6CESJB7SIBvSmBXVZBNVpBeXJBaYZBiYw"
    "Bua7B2auB6auB4ZqB8ZnCFZpCYa3CecACpc4CwdNC1dQC3dEDAdQDId0DVeKDQerDZexDTfODWf4DRf9DehHDlhYDjhsDah7"
    "DkiYDjinDfisDji1DljbDjj0DckADek0DnlrD0mBDmm3DzndD/oQD9obEFotEHpBEOpNETpsERqBECqcD7q6D6rFEBrYD7sP"
    "DssYDnsXDgsDDcsEDcsRDOsEDKsaDMsnDltIDqtzD2uDEDutEEvaEPvoEGvyEEv8EBxBEDxuEWyREGy3EJzlES0MEJ0iED1T"
    "EL15EI25EP38EZ4AEW4HEI4SEG4bEH52D76ED26dDw7GD07aDq73Do8SDd8tDa9vDQ+bC6+FCy9hCl9MCc9ECT9DCG9RCF9n"
    "CA9rB78wBn8ZBW9GBM+BBG+GBE+nBA+yBC/RA8//2Pl0WVmJWQmBWNmCWJl3WPluWPl03jjRXui2X3isYAipYCiiX9ieYBib"
    "YGieYIiVYEiMX7iLX1iPXviZXmifXdisXdi1Xai3XYi0XIjSXEjQXLi/XEi7XAjDW6jBWviyW7i3XHivXUibXaiJXoh3Xzh0"
    "X4hlXqhKXtgzXpgjXcgiXUgXXSgJW/f8W4gBWsf4WpfvWhfnWhfOWYfCWZe9Wke1WjeaWzebW4eTXPecXkeZXpeVXxelXtfq"
    "X0fwYLfyYcfeYhfMYpfLYsfaYpftY2fpYxf0Y6gPZDgSZLgrZbg1ZihQZghcZmhkZ3hcaChcaJhhaQh4aGh0aCh8Z2htZshx"
    "Zqh8Zmh8ZriOZjigZvjIZqjfZvjiZzjxaFjvaMj1aQkAaIkJaIkSaXkVaakKahkJalkmakk+aqlLawk/aokEayjya9j1bHjv"
    "bOj0bkkgbpkfbukPbrj8bjjxbcjzbJjLa5jCarjVaejLabi/Z+i0Z/imZ2igZ1iTadh9akh1aXhfaUhQaahAbAg4bIhDbdh3"
    "cDincZjacekFcnkXcplAchljcelVcXlhcaltcUmAcRmfb/nTb3nTbum0b1l5btmMbcmNbWmlbbmmbgmfbkmmbdnCbgnLbonE"
    "bznebvnzb3n6b9nxcEn2cLnucIoOcBoUcAoGb6oGb2oPb4ogb/ojcPpjcOprcHpgcGpucPqccIqpcQq2cWqqcaqwcWrScGsL"
    "cMsScUsHcVr5cbr9cnr2cysLc8sTc7s5c1s8cssxcos4cgs7cQs5cJtFbysqbws3b3tIcCtVcJtPcQtUcRtHcXtFcjtOcss/"
    "c0tTc8tRc8tWc2tccrtYcptkcxtfc1tyc2uKcvufc5uUdFuTdIvbdOvSdWvfddwgdgwkdfxLdlxldlx6duyIdzyjdvy2dtyn"
    "drzAdlzDdozvde0SdY0PdLzcdHz7dJ0FdB0LdG0idE1Hc/1Jc915dG16dE2kc+22c327cy21cp3Dcl3Vcw3gcr3ycu4Gcr4c"
    "cu4kcs43c34uc849c16kcu6ucl7Mcl8Qch8acY8YcV8mcX91cN+IcQ+XcY+Ncd+Sca/OcV/v8QAAb8A6b1A5byBAb6A+b4Bd"
    "buBzbpBoboBVbdBVbaBQbiAubnArbnATbrAMbvAPbtABbnAGbiAA7i//bd/wbe/ibM/4bE/2bH/ha9+3au+Vao+Raw+Ban9j"
    "as9ean9Tao9EaW8yaR8zaP9AZ+8+Z+80Z08vZv80Zq8gZd8cZa8LZO8HZE73Z17oaF7taM73aR73aU8Ja39FbH9ObG9Ba986"
    "aw8da+8Ua672an7aag7jac64ak65am6nag6Zai52af5RZu4BZs4SZl4YZj4jZo4qZo43Zb5HZS5IZG4/Ym45YO4kXt3+Xm3u"
    "Xm3nXs3gXc3GXQ3DXE2qW92pW32zWi3AWV3AWO28WH2eWV2fWh2aWj2jWt2bWv2VWs2RWx2KW32QXB2RXG2FW61gW/1nXE1k"
    "XL1tXR1nW+1JW90+W404Ww0+Wu1IWp1IWm1RWu1eWp1vWj1xWg1hWM1LWG1XVo1qVf1qVc1jVT1sVA1oU/1hUX1FUD0mUB0Z"
    "T80SUA0OT60ITzzsTnzoTmzhTuzfTzzhT2zSTry9Tgy0TYyxS9zFStzWSYzbSEzaRhysRpyoRwyrR4yZSKyOSPyESPx6SYx8"
    "SYxyRpxoRoxwRUx2Q+yTQ3yXQfyZQOyhQNyZQfyBQ8xzRJxyRfxgRYxeRexcSCxjSIxfSVxgTAxRSyw8S2wvTEwzTPwwTcwo"
    "TgwpThwiTrwaUCwPUDwFT4wCT6v0T2vzT0vdTrvdTlvXTdvHTBumS8umS0uRSsuOSTuRSJuMR1uMR1uGRsuBRouERlt6Raty"
    "RltnSQtTSmtOS1tETys6TsspTtshT7sST/sYUDsUUQr/UhryUdq7UkqMUyqIU0qCUtpuU8pKVWo6VVozVYosVUooVUohU6or"
    "Uvo6Uno6UZpBUnpEUlpKUYpIURpNUSpmUsqBUbqBUTqGULqcT9qoToqZTmqRTXqQTTqDTLqATIp0TDp0S6pTSxpRSnozSfop"
    "SXoGSQn/SPnuStnkS+nlTdnRTym9UAm8UNm1UUmqUjmkU/mPU/mJVPmNU6mBVTlwUpmDUQmWUGmUT6mjTTmqTMm0S1m+SMns"
    "SInsSFnlR2n1R2n7SIpFR5pERNoyQvofQgoRQDnqPsnZPinKPKm9O2m5OynAOfm9OFnMNYnPNBnAM3mpMfmLMWmKMEmULtmT"
    "LblyLVl2K5luKLlAJ9klJ+kAJ0jfJ+jPKNjLKPjPKXjPLLitMEiiMyiGNMiFNliON3ibOFibOXiSOeiWPGiHPzhkQihvQqhq"
    "QshlQ2hgQwhDRHgxRFgVQ1fpQ6fLQxelRYdsRldpR7dXSKdDSadBSnc3SxdCTDdGTkdGTuc9T4c+UBdHUNdKUWdUUqdbUudj"
    "U6dqVAd7VUeTVieQVyeWWDexWWe8WPfnWggQWhg8WmhHWkhfWohsWnh0WhhzWjh+Weh4WVh8WMh6WGhzWAh1WAh7V4iCVuit"
    "VkiyVYjZVgjkVpjhVujlV1j1VzkEVukIVqkbVnkeVnktVflIVmlgVlloVflrVjluVgmAVmmJWJmZWXmbWcmXWgmbWimKWbmD"
    "WalxWgloWhlcWclZWblRWhlGWgk6WykrW7kwXAkpXLk2XMlHXUlMXTliXdl9XemQXRm0XSnLXYnYXdnaXknXYCmhYEmpYNmy"
    "YSmsYZm8YOmNYHmOYFmfYBmdX4mBX6l7YAl9YDlxYJl+YMl6YOlpYTloYRldYAlRX+lIXxlEXkk6XZk/XVlJXSlHXSk6XIkr"
    "XQkoXRkbXOkNXIkVXGkPXGkJXMkDXJkBW9kJW7kFWykRWskRWvkGWpkKWokDWekHWej/Wjj2WzjwXJjcXajeXjjRx6VCR7VL"
    "RyVKRyU/R6VC"
)

COUNTRY_BORDER_VERTEX_COUNT: int = 1558

COUNTRY_BORDERS_B64: str = (
    "uKnKN8mqN8mJOMmFOUl/OhldO1lQPMlNPNlSPZldPklaPslePzlaP1mBPcmsPWmtPKm9zzc+T0dYUNdhUZdxUxd+U0ebU6ed"
    "UmedUmd3UJd4UIdtUCdqTydsTydATuc95vIzZ0I5Z7I5aDIlaYITanH6adHkaqHSatG8cYG84BUEYHT8YXT8YbTsYETcX/TS"
    "X/SsXwSWXwSAXuR7XnR+XZRTXeROXvRZYDRUYJRJYQRCYQQ9YVQ6YlQSYiQIYjPtYpPOYxPJYxPFYtPFYtKK0mOvUrOZVOOD"
    "VSNyVJNrVMNhVcNVVpNEVpMwVkMwVkMRV0LnVxLL4PouYRooYXopYeoiYeoaYmoQY9ocY3ooY/opZLpBZMpTY/p5ZEqFZEqX"
    "Y+qmZCqpZBq5ZHq8ZOqqZUq1ZXqyZaq9Ziq1Zmq6ZqrlZ1sRZzsmZnspZqs1ZmtEZgtDZrtqZotmZft0ZCuOZIuUZBukZEu0"
    "Y1vNY2vbYvvhYovZYnvPYbvPYWvIYauyYFupX+uNXruXXouQXhuQXnuEXntcXstMXqtFXjtDXlspXgsnXOsIXTsFXUr2Xdr0"
    "XdrvXorvXxriXurBX5q2YGqZX/p8XVp8XVp2XhpnXbpV3gsnXfsqXYshXTspXWsxXQs+XIswXJsjXRsjXPsUXBsLXCsCW9r/"
    "W6sHWxsJWmsDWor0Wvr0W6rZXHrFXTq/XUqvXXqrXgqqXmqaXbqHXVqJXVp8uY5EPi5Dua2NOV2OwWzfQPzhQIzpQKz3QR0D"
    "QN0OQQ0XQw0lQv08mPUGGQTzGpTzmtTzGwTNG3TJG/TJG+TBHDS9HPS8HUTFHbTJHhTHH5TSIATQICTVIJTPIOTTISTNIfTL"
    "IhTPIvTNJFTTJJTaJfTXJmTfJwTfJ7TlKFTlKbTdKnTkKyTjK8TnLOT3LSTzLpT1LuUCL9UEMHUOMEUdL8UjMFUoMFU1LwVL"
    "LhVuLcVwLLVlLGV9LIWGLRWQLbWSLdWYLWWdLNWdLCWMKoVwJ+VnsvTfM4ToMjT1MYTxL7T8L9UEuhldOglJOXlDOSlGN5lC"
    "NzlNN1lQNplRNplJN0lAN2k3N7k0N4kuN5kkN/khN/kUODkTOBj8Otj3OsjpOxjqOxjkOujcOljYOkjGO9i5O6iMu+iKPHiP"
    "PMiaPMigPHilPXi2Psi6P7jIQvjSQ5jdQtj+Q1kDQ6kVQ4kdQ7kjQ7k3QwlDQ0lSQnleQaleQZliQGlTPflKPMlNvsnZP2nS"
    "QfnSQwnfQwnmQ4nwQ4n/RbofRrosSBosv1mBQBmBQVmOQwmCQ+mRQ8mXQymbQymjQomxQmnBQwnPQsnczMm0TAmjSamcR8mL"
    "R4mFRimCR1l/R5l5SKl5SLl0SIlsR+lwRvlkRuleR1lVRqlJRrkwR2klR0kdRlkXRikPRdkXRlkKRykLR5kFSPj9SPj5SgkA"
    "Sij9SykFSxkPTjkPTjkcT6kcT6mjx+kER4j3RrjuRmjkRmjVRijXRZjMRUitRkiqRsieRxihRxivR7ipSXimSXieSfieSjia"
    "SyieS9itTni0TyirUEioUKi0TekPzgTQTTTNTNTQ5zjxZvkCZpkCZqjf3g3PXn3NXo3TX13VX/3SYD3cYB3pYn3/Yf3jYf3R"
    "Yq3NYy2/Y12sZY2YZf19Zd1gZX1XZV1dZO1dY/1MY61MYz08Y70UYz0EYuzqYwzRY7y/Y5ybY+yLZGyJZPxkZExYY9xdY1xS"
    "Y4w2Y+wuZBwZYvvh3booXTofXUoaXjoFXtnG4XmyYcmzYfm5YgnEYqnDY0nHY3mwY8mpY7mgY/mSZGmOZGmFZMmHZTl/ZQlp"
    "ZblkZelzZjloZvldZ3lfZ+lAaKk7aNk2aRk7abk3ailAakk+6wk/bKlmbSlVbalabilQbslXb5lKcBlUcJlDcRlFcXlh4Kl8"
    "YNl/YImO8RlFcZlKcdk7cakpcRkkcMkZcOj+cUjxcRjjcJjicLjMcFjJcFi+bgiabciebYiabYiPbNiHa+iIa5iPariLadh9"
    "q7i5LAi/K4jFK1jSK8jiLmjiLZjsLOjtLQj1LgkJLckTLekjLnknLoktLzk0MElOMCliLqlrLalqLblhLPldLJljLKlqLPls"
    "LPl1q2lJK6lEK3k/KskzKjk7Kkk/KzlNK2lJzSQTTLQNTKP0TEP0TEPvS6P7S2P6S2PsSlPmqoVwKpV3KTWcKLWiKGWdJ/Wg"
    "rbWSLuWWLvWJMBWFMEVsMUVtMaVqMcVtMxVxM4VvM7VpNGVpNHVTNUVPNUVSNjVPNyUkN8UYOQUYOPUJOCT3OCTdOUTeONTU"
    "ONTKOTTGOUS/OZTBOqS2OxS5O0TAPETCPPTaPPTkPzTqP9TjQGTjQGTsQLTsQMTlQTTlQTT7QXT/QMUFQIUNQIUWQZUvQcUk"
    "QrUjQuUeQqUyQzVKQ7VNQ5VVQ0VUQtVaQfVVQUVZQOVgQWVzQUWDQcWDQYWlQvW0saVqMeVqMjVfMgVBMCU2s4ToNETvNVTr"
    "NbTvNxTyODTpvZRuPNRsPNR2PHR7PMSBPdSKPiSYPuSkP1SoP+SmP/SpPxS6PlTAPmTaPhTjPVTbPPTkv+SmQEScQESPQPR/"
    "xSSKRXSLRaSRRiSQyFTUSETNR2TCRoS+RnTERUTHRPTNRPTiRFTqRFUCQzT8QlUCQgT8QZUDQOUHxdRQRlRTRrRQRsRVx+Qx"
    "R5RFR8RIyTQeSWQlScQlSfQsSdQwSoQ6SmQ/SqROyYQZSdQYSdQRSkQHSrQJSyQUycP/SkQHzKQKS0QJS0QMxfVYRYVPRQVS"
    "RMVIRDVFQ7VNxDV1Q5V0Q2VtQuVrQVV8xBWaQ3WUQpWZQaWT5FgcY3gwYthcYdhUYchMYThEYOhEYQhJYLhNYDhQYAhMX3hP"
    "X1hVXwhU3jghXhgUXmgHXkgDXpfuXtfqsElOMLk+MWk7MkkpM2kfMzkzNJlJNPlYNLlZNLliNBl1MZlzMClirmjiMHjiMHjt"
    "MwjtM0kHMwkMM2kfs7iFM/iRM5ifM7jPM1jXM0jzM7kRM3kdy3dES7dIS8daS2dnSmd1SRd9SMd7SPdPSMdCyVdASZdiSddU"
    "SadBymd1Sud7SseGSweTSwfAS4fDUbe2UcfITfgjTYgjTZgwS/gwSxgpSugPSqgLSqfzSZfcSZfSSFfER1fCRye7R3e5Rzey"
    "R0ekR6ehR6edSBegSLeYSGeMSJd9SNd903edUcfIxFgVRngSR3gISDgQSLggSEgpR6grRggeRHgeySikSNifSaiUSUiLSYh9"
    "SRhmSXhYSVhNSdg9SZguSEgpyHgYSPgYSSgLSfgESpgEzZgwTehAUKiIUGiaT/igUEioyNihSJilSDijR6iaRPiFRLh9RQhz"
    "RJhpQ2hgxUitRGilQ1ikQii0QTi1QZijQZhtxDgMROgGRegIRzgER5f/R9gAR9gKw4ffRHfbRdfiR8feR9gAx1fCRtfORwfY"
    "RtffwxeoRAepRJeeReehRhemRvehR0ekxXefRTeXRheRReeIRyeBRvdyRldpx9dTSGdjSPdkxNd9RfeLwnjRQqjCQZi2xdkX"
    "Q7k3vJiTPNiPPGiHvSh+PZiGPgiCPkiOPpiPPkiVPjifPpiiP5iiQAidQNiiQOiXQZiUwLhrQMiAQZiAuXl0OIl8N8l4Nyl6"
    "NklzNhl5NXlXNPlYs4kINJj4Ntj5NtkRODkQt8mJN0mFNlmJNimRNZmVNLmWNAmONHmHNZmHNhl5rPlsLalqvflKPelRPllU"
    "Pkla14mPV6mXV1mXVwmUVxmQVqmNVpmQVkmNVmmSVhmSVPmNVjmF2JmZWJmeWEmgV6mX1wmUVmmS14iCVwiCVkhxVbhxVYhr"
    "VthnV7hWWDhVWKhcWThfWkhf06edVHedVVfEVafIVffWVnfWVufxVzfzWPfn1YhrVJhwUthuUohqUVh1UXh6UKiI1zmWVvmi"
    "V7m5Vtm9VmmkVamwVVmqVTmhVMmaVNmN0op9Ukp/0bqBUbp7USp8UQp3T/pxUFpPUTpK0YpIUZpB1EomVEoeVJobVKoRVVoa"
    "VUoh17m5WHnSWdnVWnnhWmn9WZoEWVoMWPoMWLoHWCoEV3oMVxoaVoogVgoeVgoiVaoiVUoo1KoRVLn8VincVtm9y9pcTYpP"
    "TjpxT6p5UCpzyKyOSYyMShyTSjyiSdy2Sly7ShzFSMzGSDyzR8y4R3yixGyJRAx+RGx9RJxyxwxhSHxsSdxnSrxcS3xlTRxT"
    "TTxYTgxdToxyTkx3Tdx4TdyATHx9TNyJTPyeTGynS6ynSxyxSiyszoxyTzx+TwyGT9yET/yKTsyVTsyjTiyoTbydTUyrS0zE"
    "SszHShzFzrwaT0wZTywdT6weT9wjURwlUPwuUnw6Uuw6U2xIUzxQVBxTVCxZU4xiUmxiUdxXUPxWURxiUHxkUExsT7xoT1x2"
    "T4x+Tzx+z/yKUDykUJyuUDy9T8y8T4zBT1zN232zWt2b3G2FXb2jXX2yXd2wXi3CXo3GXi3O430vYj0hYe0kYe02Yi0+YX1S"
    "YT1RYS03YI0nX90KYAz4X5zyXxz4XnznXfy3XZypXlx7XlxHX3w8X/wnYDwKYHwGYVwKYewCYovpYwvmz6weUMwYUMwVUFwT"
    "ULwMUcwaUfv+Unv9UsvvUlvrUfvzUWvpUTvwUMvvT6v00NsHUVsPUUsoUtseUysWU+sjU9swVgtOVotOVutYV0tOWGtGWLtM"
    "WKtqWTt1WGuBV9uAV3uFVxuEVyt8Vmt/VXuaVSuTVHuPU3uzU1vDUvvJUsvpU9vqU/vxU0vyUvv8UxwWU4wXU7wTU9wcVMwz"
    "VKw9VOxFVHxKVDxGVBxT02vyVBv/U7wT1XuaVZufVWuoVAvQU9vq0dq7Uqq/UwrQU1rPU3rJVBrJVGq+VTq0VNrHVTryVdrz"
    "Vkr5VqsUVxsTV7sfWCsbWCsmWPsuWasqWfsxWmtWWgtfWYtiWTt12msDWmsTWrsWWrsdW1slWzsrWlssWhsxWqtBWptUWmtW"
    "1Tq0Vdq+Vkq9Vmq1V3qwV9q1V+qwWVq4WRrDWSrMWXrOWcreWmrgWorqWsrrWor03JsnXGsjXIsXXBsWXAtGW1tIW0tTWptU"
    "3huQXUt5XTtqXLtmXLtSXFtHXAtG2Vq4Weq3WfquWpqhWwqMWvp3Wnpl2mn9Wvn3Wzn5XAn1XDn9W6oFW4oMXCoiW+omW5oi"
    "Wzos2XmbWcmhWimhWhnBWnnh24oMXAoIXJnwXTnvXVn/XQoGXNoDXJoKXFoGXAoQW4oR8RjqcEkLbzkMbukP5QlpZPlfZHlb"
    "ZOkgZKkLZUkHZXkOZlkLZpkiZvklZzkuZ4ktZ+lA4DlQYFlBYQlIYPlVYjlGYnk5YekaYikHYgkCYmj7YtkDYykAY9kQZKkL"
    "4ukAYyj1YvjhYzjbYyjXY8jHY+i/Y7i+Y9i4ZAi4ZBiwZMimZaigZdijZjig5pkCZlkL4gkCYej7YOjvYIjRYUi44jjBYejA"
    "Yei5Yci8YSi2YQimYTiMYXiKYTh9YXhrYdhwYZh2Ych3YeiKYbiTYliSYriaYoijYtitYqi7YojAYjjBYfjLYojsYmj74FlB"
    "YUk/Ykku3xlEX2k1XwkiXykEX5j/X6kCX9j1YBj0YMjl59jvaBkaZ4kt6RkUaTkeaNk25FiqY7iLYziOYria4chtYfhgYdhU"
    "4yhGZNhEZNhKZRhNZghO5xhgZxhw3dk+XbkpXWkoXUkeXYkWXWkFXdkEXhj+XrkFXwj/X3kB3bkpXYkuXQko3CjlXQjvXWkF"
    "3YnYXYnkXTnv3cjcXljgXkjkXgjpXTjqXQjv4KjWYCjcX+jYYCi1X9izXjjR4FicYEiuYNizYQi84Vh2YQh1YQhoYLhlYMhe"
    "YIhSYLhN4zhAY6hE5HglZJg4ZBhG3ceZXgehXbekXce0XWe3XTeyXDevXCeqW7evW0esWxewWler5yepZmepZke54QidYGie"
    "3Vn/XSoQXaoMXcoPwz0TQt0YQx0aQx0gQ90h4ojAYyjWyQnqSOnhSgnRSlnHSnm8Skm2SqmvShmrSkmey5nmS9nrTHntTEny"
    "TEoTTAoWTOokTTouTYpP2OmCWPl0z6kcVMkcVVkYVnkew+mRRSmDRYl2RimCyOnhSEnZR9naR8nmR4nkRonwRaoWRbofyCnq"
    "R8nmvzlaPwlQwnleQrljQolqQrl7QwmC3+jYX+jcX5jZX0jeXljT3bjqXhj+3gj1Xlj3XsjsXmjmXuja3mjmXkjk"
)


@dataclass(frozen=True)
class GlobeRegionSpec:
    """Clickable geopolitical macro-region (sector) for 3D Globe Orbit-to-Theater Zoom."""

    id: str
    name: str
    short_label: str
    lat: float
    lon: float
    zoom: float
    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    map_preset: str


# Ordered carefully so MENA takes precedence over Europe/Africa in the Eastern Mediterranean overlap
GLOBE_REGIONS: tuple[GlobeRegionSpec, ...] = (
    GlobeRegionSpec(
        id="europe",
        name="Europa & Osteuropa",
        short_label="Europa",
        lat=51.0,
        lon=17.0,
        zoom=2.35,
        lat_min=35.0,
        lat_max=72.0,
        lon_min=-12.0,
        lon_max=52.0,
        map_preset="Europa",
    ),
    GlobeRegionSpec(
        id="mena",
        name="Nahost & Persischer Golf",
        short_label="Nahost & Golf",
        lat=29.2,
        lon=43.5,
        zoom=2.55,
        lat_min=12.0,
        lat_max=42.0,
        lon_min=25.0,
        lon_max=64.0,
        map_preset="Nahost & Persischer Golf",
    ),
    GlobeRegionSpec(
        id="americas",
        name="Amerikas & Karibik",
        short_label="Amerikas",
        lat=22.5,
        lon=-82.0,
        zoom=2.05,
        lat_min=-56.0,
        lat_max=72.0,
        lon_min=-142.0,
        lon_max=-32.0,
        map_preset="Lateinamerika & Karibik",
    ),
    GlobeRegionSpec(
        id="indopacific",
        name="Indopazifik & Ostasien",
        short_label="Indopazifik",
        lat=24.5,
        lon=111.0,
        zoom=2.15,
        lat_min=-46.0,
        lat_max=56.0,
        lon_min=64.0,
        lon_max=179.0,
        map_preset="Indopazifik & Asien",
    ),
    GlobeRegionSpec(
        id="africa",
        name="Afrika",
        short_label="Afrika",
        lat=3.5,
        lon=19.5,
        zoom=2.0,
        lat_min=-36.0,
        lat_max=36.0,
        lon_min=-20.0,
        lon_max=52.0,
        map_preset="Afrika",
    ),
)

GLOBE_REGIONS_BY_ID: dict[str, GlobeRegionSpec] = {r.id: r for r in GLOBE_REGIONS}

# ISO 3166-1 alpha-2 -> (lat, lon, region_id) for clickable origin nodes & 2D map country zoom
COUNTRY_CENTROIDS: dict[str, tuple[float, float, str]] = {
    # Europe & Eastern Europe
    "DE": (51.2, 10.4, "europe"),
    "AT": (47.6, 14.5, "europe"),
    "CH": (46.8, 8.2, "europe"),
    "FR": (46.6, 2.2, "europe"),
    "GB": (54.0, -2.5, "europe"),
    "IE": (53.4, -8.2, "europe"),
    "NL": (52.2, 5.3, "europe"),
    "BE": (50.8, 4.5, "europe"),
    "LU": (49.8, 6.1, "europe"),
    "ES": (40.4, -3.7, "europe"),
    "PT": (39.6, -8.0, "europe"),
    "IT": (42.8, 12.6, "europe"),
    "PL": (52.1, 19.1, "europe"),
    "CZ": (49.8, 15.5, "europe"),
    "SK": (48.7, 19.7, "europe"),
    "HU": (47.2, 19.5, "europe"),
    "RO": (45.9, 25.0, "europe"),
    "BG": (42.7, 25.5, "europe"),
    "GR": (39.1, 21.8, "europe"),
    "HR": (45.1, 15.2, "europe"),
    "RS": (44.0, 21.0, "europe"),
    "SI": (46.1, 14.9, "europe"),
    "BA": (43.9, 17.7, "europe"),
    "AL": (41.2, 20.2, "europe"),
    "SE": (62.0, 15.0, "europe"),
    "NO": (61.5, 9.5, "europe"),
    "FI": (64.0, 26.0, "europe"),
    "DK": (56.1, 9.5, "europe"),
    "IS": (64.9, -19.0, "europe"),
    "EE": (58.6, 25.0, "europe"),
    "LV": (56.9, 24.6, "europe"),
    "LT": (55.2, 23.9, "europe"),
    "UA": (49.0, 31.2, "europe"),
    "BY": (53.7, 28.0, "europe"),
    "MD": (47.4, 28.4, "europe"),
    "RU": (56.2, 41.0, "europe"),
    # Middle East & Persian Gulf (MENA)
    "IL": (31.5, 34.8, "mena"),
    "PS": (31.9, 35.2, "mena"),
    "LB": (33.9, 35.9, "mena"),
    "SY": (35.0, 38.5, "mena"),
    "JO": (31.2, 36.5, "mena"),
    "IQ": (33.2, 43.7, "mena"),
    "IR": (32.8, 53.5, "mena"),
    "TR": (39.0, 35.2, "mena"),
    "SA": (24.0, 45.0, "mena"),
    "AE": (24.2, 54.4, "mena"),
    "QA": (25.3, 51.2, "mena"),
    "KW": (29.3, 47.5, "mena"),
    "BH": (26.0, 50.5, "mena"),
    "OM": (21.5, 55.9, "mena"),
    "YE": (15.6, 48.5, "mena"),
    "EG": (26.8, 30.8, "mena"),
    "CY": (35.1, 33.4, "mena"),
    "GE": (42.3, 43.4, "mena"),
    "AM": (40.1, 45.0, "mena"),
    "AZ": (40.4, 47.6, "mena"),
    # Americas & Caribbean
    "US": (39.5, -98.4, "americas"),
    "CA": (56.1, -106.3, "americas"),
    "MX": (23.6, -102.5, "americas"),
    "CU": (23.1, -82.4, "americas"),
    "VE": (10.5, -66.9, "americas"),
    "CO": (4.6, -74.1, "americas"),
    "BR": (-14.2, -51.9, "americas"),
    "AR": (-35.0, -64.0, "americas"),
    "CL": (-33.5, -70.7, "americas"),
    "PE": (-9.2, -75.0, "americas"),
    "EC": (-1.8, -78.2, "americas"),
    "BO": (-16.3, -63.6, "americas"),
    "UY": (-32.5, -55.8, "americas"),
    "PY": (-23.4, -58.4, "americas"),
    "PA": (8.5, -80.8, "americas"),
    "CR": (9.7, -83.8, "americas"),
    "DO": (18.7, -70.2, "americas"),
    "PR": (18.2, -66.5, "americas"),
    "JM": (18.1, -77.3, "americas"),
    "GT": (15.8, -90.2, "americas"),
    # Indo-Pacific & Asia
    "CN": (35.0, 104.0, "indopacific"),
    "TW": (23.7, 121.0, "indopacific"),
    "HK": (22.3, 114.2, "indopacific"),
    "JP": (36.2, 138.3, "indopacific"),
    "KR": (36.5, 127.8, "indopacific"),
    "KP": (40.3, 127.5, "indopacific"),
    "IN": (21.1, 78.9, "indopacific"),
    "PK": (30.4, 69.3, "indopacific"),
    "BD": (23.7, 90.4, "indopacific"),
    "AF": (33.9, 67.7, "indopacific"),
    "KZ": (48.0, 66.9, "indopacific"),
    "UZ": (41.4, 64.6, "indopacific"),
    "VN": (14.1, 108.3, "indopacific"),
    "TH": (15.9, 100.9, "indopacific"),
    "MY": (4.2, 101.9, "indopacific"),
    "SG": (1.35, 103.8, "indopacific"),
    "ID": (-2.5, 118.0, "indopacific"),
    "PH": (12.9, 121.8, "indopacific"),
    "AU": (-25.3, 133.8, "indopacific"),
    "NZ": (-41.3, 174.8, "indopacific"),
    # Africa
    "ZA": (-29.0, 24.0, "africa"),
    "NG": (9.1, 8.7, "africa"),
    "KE": (-0.0, 37.9, "africa"),
    "ET": (9.1, 40.5, "africa"),
    "MA": (31.8, -7.1, "africa"),
    "DZ": (28.0, 1.7, "africa"),
    "TN": (33.9, 9.5, "africa"),
    "LY": (26.3, 17.2, "africa"),
    "SD": (15.6, 30.2, "africa"),
    "GH": (7.9, -1.0, "africa"),
    "SN": (14.5, -14.5, "africa"),
    "TZ": (-6.4, 34.9, "africa"),
    "CD": (-4.0, 21.8, "africa"),
}


def resolve_region_for_coords(lat: float, lon: float) -> str:
    """Resolve a (lat, lon) coordinate to its primary OSINT macro-region ID."""
    # Check MENA first in the Eastern Mediterranean / Caucasus overlap
    if 12.0 <= lat <= 42.0 and 25.5 <= lon <= 64.0 and not (lat > 40.8 and lon < 39.0):
        return "mena"
    if 35.0 <= lat <= 72.0 and -22.0 <= lon <= 60.0:
        return "europe"
    if -56.0 <= lat <= 72.0 and -165.0 <= lon <= -28.0:
        return "americas"
    if -46.0 <= lat <= 58.0 and 60.0 <= lon <= 180.0:
        return "indopacific"
    if -36.0 <= lat <= 36.0 and -22.0 <= lon <= 54.0:
        return "africa"
    # Fallback to nearest region center
    best_id = "europe"
    best_dist = float("inf")
    for reg in GLOBE_REGIONS:
        d = (lat - reg.lat) ** 2 + (lon - reg.lon) ** 2
        if d < best_dist:
            best_dist = d
            best_id = reg.id
    return best_id


def resolve_region_for_iso2(iso2: str | None) -> str | None:
    """Resolve an ISO-2 country code to its OSINT macro-region ID."""
    if not iso2:
        return None
    entry = COUNTRY_CENTROIDS.get(str(iso2).strip().upper())
    return entry[2] if entry else None


def get_country_centroid(iso2: str | None) -> tuple[float, float] | None:
    """Return (lat, lon) centroid for an ISO-2 country code, if known."""
    if not iso2:
        return None
    entry = COUNTRY_CENTROIDS.get(str(iso2).strip().upper())
    return (entry[0], entry[1]) if entry else None


