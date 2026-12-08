"""Outlook COM transport. --validate-only prepares and discards without sending."""
import argparse
import json
from pathlib import Path
import sys


def prepare_message(outlook, request):
    if request.get('confirmed_by_user') is not True:
        raise ValueError('Sending requires explicit confirmation in the report app.')
    attachment = Path(request['attachment']).resolve()
    if not attachment.is_file():
        raise ValueError('The Excel attachment is missing.')
    accounts = [a for a in outlook.Session.Accounts
                if a.SmtpAddress.lower() == request['from'].lower()]
    if len(accounts) != 1:
        raise ValueError('The selected sender is not a configured Outlook account.')
    message = outlook.CreateItem(0)
    try:
        # Outlook's account is an object reference (PROPERTYPUTREF), not a scalar.
        import pythoncom
        message._oleobj_.Invoke(message._oleobj_.GetIDsOfNames('SendUsingAccount'),
                               0, pythoncom.DISPATCH_PROPERTYPUTREF, 0, accounts[0])
        if message.SendUsingAccount.SmtpAddress.lower() != request['from'].lower():
            raise ValueError('Outlook did not select the requested sender account.')
        message.Subject = request['subject']
        message.BodyFormat = 2
        message.HTMLBody = request['html']
        for kind, addresses in ((1, request['to']), (2, request['cc'])):
            for address in addresses:
                recipient = message.Recipients.Add(address)
                recipient.Type = kind
        if not message.Recipients.ResolveAll():
            raise ValueError('Outlook could not resolve every recipient. Nothing was sent.')
        message.Attachments.Add(str(attachment))
        return message
    except BaseException:
        message.Close(1)  # olDiscard
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('request', type=Path)
    parser.add_argument('--validate-only', action='store_true')
    args = parser.parse_args()
    attempted = False
    initialized = False
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        initialized = True
        request = json.loads(args.request.read_text(encoding='utf-8'))
        outlook = win32com.client.Dispatch('Outlook.Application')
        message = prepare_message(outlook, request)
        if args.validate_only:
            message.Close(1)
            print(json.dumps({'status':'validated_without_sending'}))
        else:
            attempted = True
            message.Send()
            print(json.dumps({'status':'submitted_to_outlook'}))
        return 0
    except BaseException as exc:
        print(json.dumps({'status':'unknown_check_outlook' if attempted else 'failed_before_send',
                          'error':str(exc)}))
        return 1
    finally:
        if initialized:
            pythoncom.CoUninitialize()


if __name__ == '__main__':
    sys.exit(main())
