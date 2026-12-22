"""CSV ve XLSX işlemlerinin terminal komutları. Yardım için python -m src.cli --help."""
import argparse
from datetime import date
from dataclasses import asdict,replace
import json
from pathlib import Path
from .importing import ImportConfig,inspect_file
from .general_reports import write_report
from .questions import QUESTION_CATALOG
from .question_io import answer_file_question

# Terminal komutunu ve seçeneklerini oku. Dosya inceleme, rapor veya soru akışını başlat.
def main(argv=None):
    parser=argparse.ArgumentParser(description='Local sales analysis for reviewed CSV/XLSX mappings.')
    # Alt komutlar aynı terminal aracında farklı işlem akışları açar.
    commands=parser.add_subparsers(dest='command',required=True)
    inspect=commands.add_parser('inspect',help='Preview and suggest mappings; no analysis')
    inspect.add_argument('file',type=Path);inspect.add_argument('--config',type=Path)
    inspect.add_argument('--template',type=Path,help='Save an unreviewed mapping draft')
    analyze=commands.add_parser('analyze',help='Validate input and generate an HTML report')
    analyze.add_argument('file',type=Path);analyze.add_argument('--config',type=Path,required=True)
    analyze.add_argument('--output',type=Path,required=True);analyze.add_argument('--json-output',type=Path)
    analyze.add_argument('--confirm-mapping',action='store_true',help='Confirm this mapping after review')
    analyze.add_argument('--save-config',type=Path,help='Save reviewed settings for reuse')
    analyze.add_argument('--filters',type=Path,help='JSON date/segment filter specification')
    analyze.add_argument('--comparison',type=Path,help='JSON baseline/current date bounds')
    commands.add_parser('questions',help='Show supported question intents and requirements')
    ask=commands.add_parser('ask',help='Execute one explicit analytical question and save a scoped JSON answer')
    ask.add_argument('file',type=Path);ask.add_argument('--config',type=Path,required=True)
    ask.add_argument('--request',type=Path,required=True);ask.add_argument('--output',type=Path,required=True)
    for name,help_text in [('compare-months','Compare the last two completed calendar months without AI'),
                           ('ask-ai','Answer a Turkish question: --tools uses OpenRouter; without it, the older OpenAI/Ollama flow')]:
        command=commands.add_parser(name,help=help_text)
        command.add_argument('file',type=Path)
        command.add_argument('--config',type=Path,required=name!='ask-ai')
        command.add_argument('--reference-date',required=name!='ask-ai',help='Explicit business-local date: YYYY-MM-DD')
        command.add_argument('--output',type=Path,help='Optional scoped JSON answer (includes source and warnings)')
        if name=='ask-ai':
            command.add_argument('--question',help='Initial question; optional with --interactive')
            command.add_argument('--provider',choices=['openai','ollama','openrouter'],
                                 help='Default: openrouter with --tools, otherwise openai. '
                                      'openrouter reads OPENROUTER_API_KEY from .env and works only with --tools; '
                                      'ollama serves the older non-tool flow')
            command.add_argument('--model',help='Model name; defaults to the selected provider setting')
            command.add_argument('--interactive',action='store_true',help='Continue the conversation: with --tools on OpenRouter, otherwise with local Ollama')
            command.add_argument('--tools',action='store_true',
                                 help='Use native tool calling (sales_tools) through OpenRouter: structured periods and comparisons. '
                                      'With --interactive, follow-up questions keep the previous query arguments')
            command.add_argument('--no-summary',action='store_true',
                                 help='With --tools: skip the short model summary. The summary request sends the '
                                      'question and computed totals (never file rows) to the provider; '
                                      'SALES_SUMMARY=off in .env turns it off permanently')
            command.add_argument('--returns-rule',type=Path,help='Reviewed return marker rule for this file format')
            command.add_argument('--trendyol-returns',action='store_true',help='Read a Trendyol return XLSX without mapping settings')
            command.add_argument('--sales-file',type=Path,help='Sales XLSX for matching Trendyol returns to original orders')
            order_format = command.add_mutually_exclusive_group()
            order_format.add_argument('--one-row-per-order', action='store_true',
                                      help='Confirm that each data row represents one order')
            order_format.add_argument('--order-count-column',
                                      help='Daily summary column containing a single order total per date')
            command.add_argument('--sales-total-per-order', action='store_true',
                                 help='Count a confirmed order total repeated on item rows only once')
    # Terminalden gelen dosya, sağlayıcı ve çıktı seçeneklerini işlenecek değerlere çevir.
    args=parser.parse_args(argv)
    if args.command=='ask-ai':
        if args.provider is None:
            args.provider = 'openrouter' if args.tools else 'openai'
        if args.question is None and not args.interactive:
            parser.error('ask-ai requires --question unless --interactive is set.')
        if args.sales_total_per_order and ((args.provider != 'ollama' and not args.tools) or args.trendyol_returns):
            parser.error('--sales-total-per-order requires --tools or --provider ollama with a sales file.')
        if args.one_row_per_order or args.order_count_column is not None:
            if (args.provider != 'ollama' and not args.tools) or args.trendyol_returns:
                parser.error('Order count format options require --tools or --provider ollama with an order or daily summary file.')
            if args.order_count_column is not None and not args.order_count_column.strip():
                parser.error('--order-count-column requires a nonempty source column name.')
        if args.trendyol_returns:
            if args.config or args.returns_rule:
                parser.error('--trendyol-returns reads the XLSX directly. Omit --config and --returns-rule.')
            if args.provider!='ollama':
                parser.error('--trendyol-returns requires --provider ollama.')
        elif args.sales_file:
            parser.error('--sales-file requires --trendyol-returns.')
        elif not args.config or not args.reference_date:
            parser.error('ask-ai requires --config and --reference-date unless --trendyol-returns is set.')
        if args.provider == 'openrouter' and not args.tools:
            parser.error('--provider openrouter currently works only with --tools.')
        if args.tools:
            if args.provider != 'openrouter':
                parser.error('--tools runs on OpenRouter; omit --provider or use --provider openrouter.')
            if args.trendyol_returns:
                parser.error('--tools cannot be combined with --trendyol-returns yet.')
        if args.sales_file and args.sales_file.resolve() == args.file.resolve():
            parser.error('Satış ve iade için iki ayrı Excel dosyası seç.')
    if args.command=='questions':
        print(json.dumps(QUESTION_CATALOG,ensure_ascii=False,indent=2));return 0
    try:
        config=ImportConfig.load(args.config) if args.config else ImportConfig()
        if args.command=='ask-ai' and args.tools:
            # Yeni beyin sipariş biçimini dosya ayarından okur; terminal bayrakları kaydedilmiş ayarın üstüne yazar.
            orders=dict(config.orders or {})
            if args.one_row_per_order:orders.update(count='rows',column=None)
            if args.order_count_column is not None:orders.update(count='column',column=args.order_count_column)
            if args.sales_total_per_order:orders['total_per_order']=True
            if orders:config=replace(config,orders=orders)
        # Girdi ve ayar dosyalarının rapor üretirken yanlışlıkla üzerine yazılmasını önle.
        protected={args.file.resolve()}
        if args.config:protected.add(args.config.resolve())
        for name in ('request','filters','comparison','returns_rule','sales_file'):
            value=getattr(args,name,None)
            if value:protected.add(value.resolve())
        outputs=[getattr(args,name,None) for name in ('template','output','json_output','save_config')]
        outputs=[p for p in outputs if p]
        if len({p.resolve() for p in outputs})!=len(outputs):raise ValueError('Output paths must be distinct.')
        # Ayar dosyasını yalnızca --save-config güncelleyebilir. Rapor çıktısı için ayrı yol gerekir.
        for target in outputs:
            if target.resolve()==args.file.resolve() or (target.resolve() in protected and target!=getattr(args,'save_config',None)):
                raise ValueError('Outputs may not overwrite the input or mapping configuration.')
        if args.command in ('compare-months','ask-ai'):
            from .sales_assistant import READY,execute_decision
            # Tamamlanmış aylar bu tarihten hesaplanır. Böylece aynı tarih verilen çalıştırmalar karşılaştırılabilir.
            reference_date=date.fromisoformat(args.reference_date) if args.reference_date else date.today()
            if args.reference_date and reference_date.isoformat()!=args.reference_date:
                raise ValueError('Reference date must use YYYY-MM-DD.')
            if args.command=='ask-ai':
                if (args.interactive or args.returns_rule) and args.provider=='openai':
                    raise ValueError('--interactive and --returns-rule require --tools or --provider ollama.')
                options = {'model': args.model}
                if args.one_row_per_order:
                    options['one_row_per_order'] = True
                if args.order_count_column is not None:
                    options['order_count_column'] = args.order_count_column
                if args.sales_total_per_order:
                    options['sales_total_per_order'] = True
                if args.trendyol_returns:
                    options['trendyol_returns'] = True
                    options['sales_file'] = args.sales_file
                if args.returns_rule:
                    from .returns import load_return_rule
                    options['returns_rule'] = load_return_rule(args.returns_rule)
                if args.tools:
                    # Kısa model özeti: varsayılan açık; --no-summary veya .env'de SALES_SUMMARY=off kapatır.
                    from .summary import summary_enabled
                    summarize = not args.no_summary and summary_enabled()
                if args.tools and args.interactive:
                    # Yeni beyin, sohbet: her soru önceki turların query argümanlarıyla birlikte modele gider.
                    from .conversation import run_conversation
                    from .sales_tools import TOOL_EXAMPLES, tool_conversation
                    answer_turn = tool_conversation(args.file, config, reference_date, model=args.model,
                                                    returns_rule=options.get('returns_rule'), summarize=summarize,
                                                    present=True)
                    result = run_conversation(args.question or 'yardım', answer_turn, examples=TOOL_EXAMPLES)
                elif args.tools:
                    # Yeni beyin: native tool calling. Model araç + dönem formu seçer, Python hesaplar.
                    from .sales_tools import answer_with_tools
                    result = answer_with_tools(args.question, args.file, config, reference_date, model=args.model,
                                               returns_rule=options.get('returns_rule'), summarize=summarize,
                                               present=True)
                else:
                    if args.provider=='ollama':
                        from .intent_ollama import answer_natural_language
                    else:
                        from .intent_ai import answer_natural_language
                # Eski beyin: modelin yorumladığı soruyu çalıştır ve metinle birlikte sayısal cevabı al.
                if args.tools:
                    pass  # cevap yukarıda hazırlandı
                elif args.interactive:
                    from .conversation import run_conversation

                    def answer_turn(question, previous):
                        return answer_natural_language(args.file, config, question, reference_date,
                                                       previous=previous, narrate=True, **options)

                    result = run_conversation(args.question or 'yardım', answer_turn,
                                              trendyol_returns=args.trendyol_returns,
                                              has_sales_file=args.sales_file is not None)
                else:
                    result=answer_natural_language(args.file,config,args.question,reference_date,**options)
            else:
                result=execute_decision(args.file,config,READY,reference_date)
            if args.output:
                args.output.parent.mkdir(parents=True,exist_ok=True)
                args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            if not getattr(args,'interactive',False):
                print(result['text'])
            return 0 if result['status'] in ('ok','partial') else 2
        if args.command=='inspect':
            preview=inspect_file(args.file,config)
            if args.template:
                draft=ImportConfig(**{**asdict(config),'mapping':preview['suggestions'],'mapping_reviewed':False})
                draft.save(args.template)
            print(json.dumps(preview,ensure_ascii=False,indent=2,default=str));return 0
        if args.command=='ask':
            # Açık analiz isteğini JSON dosyasından al. Kullanıcı bu akışta analiz türünü doğrudan seçmiştir.
            request=json.loads(args.request.read_text(encoding='utf-8-sig'))
            answer=answer_file_question(args.file,config,request)
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(answer,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            print(f'Answer: {args.output.resolve()} | status: {answer["status"]}')
            return 0 if answer['status'] in ('ok','partial','empty','empty_ranking') else 2
        if args.confirm_mapping:config.mapping_reviewed=True
        filters=json.loads(args.filters.read_text(encoding='utf-8-sig')) if args.filters else None
        comparison=json.loads(args.comparison.read_text(encoding='utf-8-sig')) if args.comparison else None
        result=write_report(args.file,config,args.output,args.json_output,filters=filters,comparison=comparison)
        if args.save_config and config.mapping_reviewed:config.save(args.save_config)
        print(f'Report: {args.output.resolve()}')
        print(f'Readiness: {result["quality"]["status"]} | input records: {result["quality"]["input_rows"]} | analyzed: {result["quality"]["analyzed_rows"]}')
        if result['quality']['status']!='ready':
            print('Only the quality report was generated. Correct the reported issues or explicitly configure invalid_rows=exclude.')
            return 2
        if 'selection' in result:print(f'Selected records: {result["selection"]["selected_records"]}')
        print(f'Currency sections: {len(result["partitions"])}; no currencies were combined.');return 0
    except (ValueError,OSError,LookupError,ImportError,RuntimeError) as exc:
        print(f'Could not complete the request: {exc}');return 1

if __name__=='__main__':raise SystemExit(main())
