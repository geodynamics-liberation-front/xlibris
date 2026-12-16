"""Prints two names translated with the packaged table"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, '..', '..', 'src', 'xlibris', 'utl.json'), encoding='utf-8') as f:
    translation_table = str.maketrans(json.load(f))
print("été à l'eau".translate(translation_table))
print('Mühlhaus, H.-B.'.translate(translation_table))
