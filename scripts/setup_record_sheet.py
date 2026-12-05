"""One-time creation of the Record Sheet using the configured Google identity.

Run only after authorizing the app's Google connection:
  python -m scripts.setup_record_sheet
Prints the new Sheet ID; never prints OAuth secrets. This creates a NEW Sheet,
not an edit of an existing spreadsheet. Configure RECORD_SHEET_ID afterwards.
"""
from features.learn.record_store import GoogleStore, SHEETS, DRIVE, REPORT_HEADERS, PHOTO_HEADERS
import os


def main():
    store = GoogleStore()
    book = store.json('POST', SHEETS, json={'properties': {'title': 'BWTF Site Photo Records'}, 'sheets': [
        {'properties': {'sheetId': 0, 'title': 'Reports', 'gridProperties': {'frozenRowCount': 1}}},
        {'properties': {'sheetId': 1, 'title': 'Photos', 'gridProperties': {'frozenRowCount': 1}}},
    ]})
    sid = book['spreadsheetId']
    requests = []
    for tab, headers in [(0, REPORT_HEADERS), (1, PHOTO_HEADERS)]:
        requests.append({'updateCells': {'start': {'sheetId': tab, 'rowIndex': 0, 'columnIndex': 0}, 'rows': [{'values': [{'userEnteredValue': {'stringValue': h}, 'userEnteredFormat': {'textFormat': {'bold': True}, 'backgroundColor': {'red': .82, 'green': .91, 'blue': .97}, 'wrapStrategy': 'WRAP'}} for h in headers]}], 'fields': 'userEnteredValue,userEnteredFormat'}})
        requests.append({'updateDimensionProperties': {'range': {'sheetId': tab, 'dimension': 'COLUMNS', 'startIndex': 0, 'endIndex': len(headers)}, 'properties': {'pixelSize': 180}, 'fields': 'pixelSize'}})
        requests.append({'setBasicFilter': {'filter': {'range': {'sheetId': tab, 'startRowIndex': 0, 'startColumnIndex': 0, 'endColumnIndex': len(headers)}}}})
    store.json('POST', f'{SHEETS}/{sid}:batchUpdate', json={'requests': requests})
    store.json('PATCH', f'{DRIVE}/files/{sid}', params={'addParents': os.environ.get('RECORD_DRIVE_ROOT_ID', '1_6XC-BmAqGm58kdHzRbdvldvo4MHWq85'), 'fields': 'id,webViewLink'})
    print('RECORD_SHEET_ID=' + sid)
    print(book['spreadsheetUrl'])


if __name__ == '__main__':
    main()
