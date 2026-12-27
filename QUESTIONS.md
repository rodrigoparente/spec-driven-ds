# CLAUDE.md

 - The main workflow should contain the report? I always saw the report as an addon. The brainstorm seems more like to belong to the main flow. What do you think?
 - You say that is fine to skip load a skill for "one-line fixes". Isn't that a potential place where the model can bypass our workflow? We should only approve fixes through code or that is too stricty? What do you think?
 - You have a subsection that says "Small changes to an approved or done spec" and "Fixes that keep the spec true" isn't that subjective? This could be a source of problems?
 - "routine engineering specs can close out directly" what does this imply? That there is some kind of spec that cannot close directly? What is it? Isn't this bad? To have two different paths for the same skill?
 - is the "Denominators & causal humility" a universal standards? Is that really important to be on the CLAUDE.md? It don't seem to compare to the other itens. What about the "Notebook & visual discipline"? This seems more approppriate, as we have a custom way of dealing with notebooks, but it is strange, how it is written, don't you think? And what about something instructing about the code style? to keep things clean and simple, wouldn't that be nice?

# SKILL BRAINSTORM

 - You make a relation between brainstorm and spec, but you say don't draft a spec with brainstorm. Isn't that contradictory?
 - Right now, the brainstorm always lead to a spec. Isn't that too strictly? By doing so, the model will try to finish fast to execute the spec? What about if I just want to chat about something without creating a spec? Wouldn't be better to let the brainstorm open?
 - In the "01–06 for claims/metrics/models/experiments; 07–09 for software others run—often one of each" what does "often one of each" means? It is instructing the model to load one or another? isn't "for software others run" too confuse? For 01-06 you explain what preciselly for what you need, for 07-09 is bad, don't you think?
 - When i was reading the brainstorm, I was kind lost, because there was references to things in other skills that i haven't read yet. isn't that confusing to the model too? You have the process after the principess, should'nt that be different? I don't know, when reading the skill, it seems strange, as some infomation was missing.
 - This 3-5 "go fast" is really strange. Is it needed? 
 - I was reflecting about... right now, the brainstorm is a PLAN mode. But it don't build a plan, it updates de context.md, which isn't a plan either. Isn't that confusing? are we loosing things? should we add a plan folder? I would have plans and specs. Specs I would use for quick thing i know what to do. Brainstorm I would use to draft plans, which are multi-steps specs. Would that simplify things? It would be more aligned with other frameworks like superpowers and openspec? And where would live the context.md? 

# SKILL SPEC

 - Isn't strange for you to say "often one DS + one MLE", what if they need to load more?
 - Isn't "Use their ## Spec & Checks items as the coverage checklist" too restrict? What if there are more? By saying that way, you make the model don't use it's intelligence.
 - What exactly means "Carry over from brainstorm"? What if we are carry over other place?
 - It gives a lot of attention to data, but what about all the other types of things that we can draft a spec?
 - Isn't confusing to mix ds and mle tasks? You say it to handle one or another, sometimes both? Wouldn't be better to have a clear separation of resposabilities and things to do?
 - The spec skill is strange, it takes more time explaining how to deal with other things, then explaining how to write a good spec. 

# SKILL CODE

 - It seems strange that it does a lot more attention to notebook than to everything else. 
 - It gives a lot of attention to data, but what about all the other types of things that we can code?
 - It doesn't explains how to write a good code. 

# SKILL REVIEW

 - What exactly does this skill do? just check if every H#/AC# was implement right? Isn't that a waste of a prompt? Should'nt this skill have a list of usefull things to do a really good review? 
 - You say to review DS for rigor and MLE for hygiene, but can't ds have hygiene and mle rigor?
