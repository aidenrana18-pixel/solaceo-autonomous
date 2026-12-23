"""LongMemEval questions already used to develop the free memory search (2026-12-22).

``longmemeval.freeze`` leaves them out, so a later campaign only scores questions nobody has tuned on.
Split and results: docs/reports/memory-search-20261222.
"""

SEEN = frozenset((
    "00ca467f 01493427 06db6396 07741c45 078150f1 08e075c7 08f4fc43 09ba9854 0bb5a684 0ddfec37 0e4e4c46 "
    "0ea62687 10d9b85a 10e09553 118b2229 18bc8abd 1c0ddc50 1f2b8d4f 2133c1b5 21436231 22d2cb42 2311e44b "
    "25e5aa4f 2698e78f 26bdc477 28dc39ac 29f2956b 2c63a862 2ce6a0f2 2ebe6c90 32260d93 36580ce8 370a8ff4 "
    "3f1e9474 3fdac837 3fe836c9 4100d0a0 42ec0761 46a3abf7 4adc0475 4dfccbf7 4dfccbf8 50635ada 54026fce "
    "545bd2b5 55241a1f 577d4d32 57f827a0 5809eb10 5831f84d 5d3d2817 60036106 60bf93ed 60d45044 618f13b2 "
    "6456829e 6613b389 681a1674 6a1eabeb 6a27ffc2 6b168ec8 6b7dfb22 6c49646a 6d550036 6f9b354f 7024f17c "
    "71017277 720133ac 72e3ee87 73d42213 7401057b 7405e8b1 7527f7e2 76d63226 7a87bd0c 852ce960 85fa3a3f "
    "86b68151 86f00804 88432d0a 89941a93 89941a94 8a2466db 8c18457d 8fb83627 91b15a6e 982b5123 9aaed6a3 "
    "9bbe84a2 9ea5eabc a1eacc2a a3332713 a4996e51 a89d7624 aae3761f af082822 b01defab b0479f84 b29f3365 "
    "b46e15ed b46e15ee b6019101 b86304ba ba358f49 bbf86515 c18a7dc8 c19f7a0b c2ac3c61 c4a1ceb8 c5e8278d "
    "c7dc5443 c9f37c46 caf03d32 d23cf73b d24813b1 d3ab962e d52b4f67 d6233ab6 d851d5ba dc439ea3 dcfa8644 "
    "dd2973ad e01b8e2f e3038f8c e4e14d04 e56a43b9 e6041065 e61a7584 eac54adc ed4ddc30 edced276 eeda8a6d "
    "ef66a6e5 f35224e0 f8c5f88b faba32e5 gpt4_15e38248 gpt4_18c2b244 gpt4_1916e0ea gpt4_1e4a8aec gpt4_2c50253f "
    "gpt4_2f584639 gpt4_31ff4165 gpt4_372c3eed gpt4_385a5000 gpt4_468eb063 gpt4_4929293b gpt4_4cd9eba1 "
    "gpt4_4ef30696 gpt4_5501fe77 gpt4_59149c77 gpt4_59149c78 gpt4_61e13b3c gpt4_68e94287 gpt4_68e94288 "
    "gpt4_6ed717ea gpt4_70e84552 gpt4_731e37d7 gpt4_74aed68e gpt4_76048e76 gpt4_7a0daae1 gpt4_7bc6cf22 "
    "gpt4_7ca326fa gpt4_7f6b06db gpt4_98f46fc6 gpt4_a2d1d1f6 gpt4_a56e767c gpt4_ab202e7f gpt4_b5700ca0 "
    "gpt4_cd90e484 gpt4_d12ceb0e gpt4_d6585ce8 gpt4_d9af6064 gpt4_e061b84f gpt4_e072b769 gpt4_e414231f "
    "gpt4_ec93e27f gpt4_f2262a51 gpt4_f420262c "
).split())
