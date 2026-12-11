# Historical dataset audit

Source: [Motta et al. reference repository](https://github.com/FlavioAAMotta/multi-class), commit `3785df5e16dc2d6ac3be6e859626b8dc9bf9f075`.

| Population | Namespace rows | Weekly columns | First label | Last label | Weeks with positive access and zero reported volume (namespace-week pairs) |
| --- | ---: | ---: | --- | --- | ---: |
| Pop1 | 12,759 | 32 | 39_2013 | 17_2014 | 7,898 |
| Pop2 | 4,954 | 48 | 27_2013 | 21_2014 | 2,501 |

For each population, the importer joins `access_Pop*.txt` and `vol_bytes_Pop*.txt` by the `NameSpace` key and checks that `target_Pop*.txt` marks positive access in the same week. The authors' main program describes the columns as weeks and converts the volume values from bytes. The importer preserves the original labels (including week 00) and assigns a zero-based chronological index. It leaves `nsJanelas_Pop*.txt` and `*_minus_one.txt` out of the normalized dataset.

A namespace is the unit observed in these files. The supplied matrices do not establish that a namespace maps to one S3 object. Individual request timestamps, bytes per request, object creation times, and legal holds are unavailable. Neither population contains a namespace with zero accesses over its full observed span, so the extract cannot establish the prevalence of never-accessed namespaces in the original service. Zero reported volumes are preserved. Investigate their meaning before using those observations for size-based cost estimates.

The paper reports higher population counts than the distinct namespace counts in these checkout files. The numbers above describe the files at the pinned revision. A four-week history can support four-week forecasting and separate chronological partitions in both populations, with limited independent test periods, especially for Pop1. Use only features observable through each decision week and keep target windows within their assigned partition. The historical signal can support weekly frequency and time since the last active week. Use synthetic or sandbox data for object-level age, policy, and restore experiments unless additional source metadata establishes those fields.

Keep the reference checkout and derived CSV local pending confirmation of redistribution terms. No per-object S3 savings are inferred from this audit.
