# vim: set fileencoding=utf-8 :
import pickle

translation_table = {}

with open('../../src/xlibris/utl.p','rb') as f:
    translation_table=pickle.load(f)
print("été à l'eau".translate(translation_table))
print("Mühlhaus, H.-B.".translate(translation_table))
