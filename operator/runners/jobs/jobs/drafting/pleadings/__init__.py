"""The pleadings reader: one read of a matter's court papers, shared by the
pleadings and parties chart (``drafting/charts.py``) and, later, the at-issue
review.

* ``read``: the model read over the matter's pulled, wall-passed files only
  (``litigation/tools.py``'s loop), every value with its document and page;
* ``check``: code keeps a value only when it is written on its cited page, and
  works out what kind of pleading a paper is, what it amends and its causes of
  action;
* ``ledger``: the parties (one per true name), the Doe amendments, and each
  party's counsel from the newest dated paper.

No sentence the firm reads is written by a model: the chart's rows are laid by
code from the ledger (``drafting/chart_rows.py``). Nothing here names a firm,
a client or a matter.
"""
