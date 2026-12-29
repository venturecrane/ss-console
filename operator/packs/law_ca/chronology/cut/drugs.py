"""Drug and product names a page of care names: a page naming one is never taken out of its visit. $0.

A copy of the old route's list (``tasks/medchron/audit/anchors_drugs.txt``), lower case, matched as whole
words (``kinds.blocks``).
"""

from __future__ import annotations

DRUGS = frozenset(
    """acetaminophen advil aleve ambien amlodipine aspirin ativan atorvastatin baclofen benadryl biofreeze botox
    celebrex clopidogrel cortisone coumadin cyclobenzaprine depo-medrol dexamethasone diazepam diclofenac
    dilaudid diphenhydramine eliquis epinephrine fentanyl flexeril gabapentin hydrocodone ibuprofen insulin
    kenalog ketamine ketorolac lidocaine lipitor lisinopril lorazepam losartan lyrica medrol meloxicam
    metaxalone metformin methocarbamol metoprolol midazolam mobic morphine motrin naproxen neurontin norco
    omeprazole ondansetron oxycodone pantoprazole percocet phenergan plavix prednisone pregabalin propofol
    protonix robaxin simvastatin skelaxin tizanidine toradol tramadol triamcinolone tylenol valium versed
    vicodin voltaren warfarin xanax xarelto zanaflex zofran zolpidem""".split()
) | {"icy hot"}
