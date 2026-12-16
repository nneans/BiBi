-- Seed a fresh isolated database after 007 and before applying 008.
do $test$
declare
  token text:=repeat('t',64);
  prior uuid:='20000000-0000-4000-8000-000000000001';
  unresolvable uuid:='20000000-0000-4000-8000-000000000002';
  followup uuid:='20000000-0000-4000-8000-000000000003';
  stable uuid:='20000000-0000-4000-8000-000000000004';
  pending uuid:='20000000-0000-4000-8000-000000000005';
begin
  update public.bibi_control set token_hash=encode(sha256(convert_to(token,'UTF8')),'hex'),review_count=3 where singleton;
  insert into public.bibi_reviews(key_hash,review_key,data)
    select encode(sha256(convert_to(key,'UTF8')),'hex'),key,source from (values
      ('#sample1',jsonb_build_object('pid','test','name','상품1','r',4,'t',1791936000000,'m1',0,'rel',0,'txt','원문 앞부분','raw_txt','첫 검수 원문','unrelated','private-fixture')),
      ('#sample2',jsonb_build_object('pid','test','name','상품2','r',5,'t',1792022400000,'m1',1,'rel',1,'txt','한 달 뒤 배송도 느렸어요','related_review_id','root-sample')),
      ('#sample3',jsonb_build_object('pid','test2','name','상품3','r',4,'t',1792022400000,'m1',0,'rel',0,'txt','정상','raw_txt','식감이 아쉬워요'))
    ) as rows(key,source);
  perform public.bibi_review_submit(token,prior,'creator','#sample1','dismiss','[]');
  perform public.bibi_review_decide(token,prior,'reviewer',true);
  perform public.bibi_ai_enrich(token,'[{"key":"#sample1","data":{"review_id":"sample1","pid":"test","r":4,"t":1791936000000,"txt":"원문 앞부분","raw_txt":"수정된 원본"}}]');
  perform public.bibi_review_submit(token,unresolvable,'creator','#sample1','dismiss','[]');
  perform public.bibi_review_decide(token,unresolvable,'reviewer',true);
  perform public.bibi_ai_enrich(token,'[{"key":"#sample1","data":{"review_id":"sample1","pid":"test","r":4,"t":1791936000000,"txt":"원문 앞부분","raw_txt":"첫 검수 원문"}}]');
  perform public.bibi_review_submit(token,followup,'creator','#sample2','correct','[{"aspect":"delivery","quote":"배송도 느렸어요"}]');
  perform public.bibi_review_decide(token,followup,'reviewer',true);
  perform public.bibi_review_submit(token,stable,'creator','#sample3','dismiss','[]');
  perform public.bibi_review_decide(token,stable,'reviewer',true);
  perform public.bibi_review_submit(token,pending,'creator','#sample2','dismiss','[]');
end $test$;
