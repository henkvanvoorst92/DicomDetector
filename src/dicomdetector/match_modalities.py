
import pandas as pd
from tqdm import tqdm




def match_pwi_dwi(df, extra_cols=None, datetimevars=('DateTimeSelected','AcquisitionDateTime', 'ContentDateTime', 'SeriesDateTime')):
    """
    Match each PWI to the closest DWI in time within each ID.

    Parameters
    ----------
    df : pd.DataFrame
    extra_cols : list[str], optional
        Columns from the original dataframe to include for both
        the matched PWI and DWI rows.

    Returns
    -------
    pd.DataFrame
    """
    if extra_cols is None:
        extra_cols = ['SeriesDescription', 'SliceThickness',
                      'baseline', 'followup', 'DateTimeSelected',
                      'nfiles', 'same_position_number', 'scandir', 'pid', 'dcmfile',
                      #'AcquisitionDateTime', 'AcquisitionDate', 'AcquisitionTime',
                      'ImageType', #'likely_pwi', 'likely_dwi',
                     'Modality', 'AccessionNumber', 'Manufacturer',
                     'StudyInstanceUID', 'SeriesInstanceUID', 'StudyID', 'SeriesNumber']
    matches = []

    for ID, subdf in tqdm(df.groupby('ID'), desc='Matching PWI to DWI'):

        pwi = subdf[subdf['likely_pwi'] != False].copy()
        dwi = subdf[subdf['likely_dwi'] != False].copy()

        if pwi.empty or dwi.empty:
            continue

        for dtv in datetimevars:
            if dtv in pwi.columns:
                pwi[dtv] = pd.to_datetime(pwi[dtv])
            if dtv in dwi.columns:
                dwi[dtv] = pd.to_datetime(dwi[dtv])

        for _, pwi_row in pwi.iterrows():

            for dtv in datetimevars:
                time_diffs = (
                    dwi[dtv]
                    - pwi_row[dtv]
                ).abs()
                if not all(pd.isna(v) for v in time_diffs):
                    break
            if all(pd.isna(v) for v in time_diffs):
                print(f"Warning: No valid datetime found for PWI ID {ID}. Skipping this PWI row.")
                continue

            idx = time_diffs.idxmin()
            dwi_row = dwi.loc[idx]

            match = {
                'ID': ID,
                'PWI': pwi_row['likely_pwi'],
                'PWI_time': pwi_row[dtv],
                'DWI': dwi_row['likely_dwi'],
                'DWI_time': dwi_row[dtv],
                'time_difference_minutes':
                    time_diffs.loc[idx].total_seconds() / 60,
            }

            for col in extra_cols:
                if col in pwi:
                    match[f'{col}_PWI'] = pwi_row[col]
                if col in dwi:
                    match[f'{col}_DWI'] = dwi_row[col]

            matches.append(match)
        # except Exception as e:
        #     print(f"Error matching PWI and DWI for ID {ID}: {e}")
        #     continue

    return pd.DataFrame(matches)


def match_dwi_blfu(
    df,
    reference_dict,
    extra_cols=None,

    alternative_ID='org_ID'
):
    if extra_cols is None:
        extra_cols = ['ID', alternative_ID, 'DateTimeSelected', 'hours_to_evt',
                        'SeriesDescription', 'SliceThickness',
                        'nfiles', 'same_position_number', 'scandir', 'pid', 'dcmfile',
                        #'AcquisitionDateTime', 'AcquisitionDate', 'AcquisitionTime',
                        'ImageType', #'likely_pwi', 'likely_dwi',
                        'Modality', 'AccessionNumber', 'Manufacturer',
                        'StudyInstanceUID', 'SeriesInstanceUID', 'StudyID', 'SeriesNumber']

    rows = []
    #for ID, subdf in tqdm(df.groupby('ID'), desc='Matching DWI baseline and follow-up'):
    for ID, subdf in tqdm(df.groupby('ID'), desc='Matching DWI baseline and follow-up'):

        baseline_label = reference_dict.get(ID)
        if baseline_label is None:
            continue

        if alternative_ID is not None:
            ID2 = subdf[alternative_ID].iloc[0]
            subdf = df[df[alternative_ID] == ID2].copy()

        dwi = subdf[subdf['likely_dwi'] != False].copy()

        baseline = dwi[dwi['likely_dwi'] == baseline_label]

        if len(baseline) != 1:
            continue

        baseline = baseline.iloc[0]
        baseline_time = baseline['DateTimeSelected']

        dwi['hours_from_baseline'] = (
            dwi['DateTimeSelected'] - baseline_time
        ).dt.total_seconds() / 3600

        dwi = dwi[dwi['likely_dwi'] != baseline_label].copy()

        used = set()

        windows = {
            '8_30h': {
                'mask': dwi['hours_from_baseline'].between(8, 30),
                'target': 24,
                'preference':1
            },
            '4_72h': {
                'mask': dwi['hours_from_baseline'].between(4, 72),
                'target': 48,
                'preference': 2
            },
            '72_120h': {
                'mask': dwi['hours_from_baseline'].between(72, 120),
                'target': 72,
                'preference': 3
            }
        }

        for window_name, cfg in windows.items():

            candidates = dwi[cfg['mask']].copy()

            if len(candidates) == 0:
                continue

            candidates = candidates[
                ~candidates['likely_dwi'].isin(used)
            ]

            if len(candidates) == 0:
                continue

            candidates['distance_to_target'] = (
                candidates['hours_from_baseline'] - cfg['target']
            ).abs()

            followup = candidates.sort_values(
                'distance_to_target'
            ).iloc[0]

            used.add(followup['likely_dwi'])

            row = {
                'ID': ID,
                'window': window_name,

                'baseline_dwi': baseline['likely_dwi'],
                'baseline_time': baseline_time,

                'followup_dwi': followup['likely_dwi'],
                'followup_time': followup['DateTimeSelected'],

                'hours_from_baseline':
                    followup['hours_from_baseline'],

                'preference': cfg['preference']
                #'duplicate_ID': baseline['ID2']
            }

            for col in extra_cols:
                row[f'{col}_baseline'] = baseline[col]
                row[f'{col}_followup'] = followup[col]

            rows.append(row)
    dwiblfu = pd.DataFrame(rows)
    #new ID using bl and fu SeriesInstanceUID to avoid duplicates
    dwiblfu['combined_uid'] = (
            dwiblfu['SeriesInstanceUID_baseline']
            .astype(str)
            .str[-10:]
            + '--' +
            dwiblfu['SeriesInstanceUID_followup']
            .astype(str)
            .str[-10:]
    )

    dwiblfu['ID'] = (
            dwiblfu['ID'].astype(str).str.split('-').str[0]
            + '-'
            + dwiblfu['combined_uid']
    )

    selected_dwiblfu = (
        dwiblfu.sort_values('preference')
        .groupby('ID', as_index=False)
        .first()
    )
    return dwiblfu, selected_dwiblfu
